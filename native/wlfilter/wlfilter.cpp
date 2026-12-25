// SPDX-FileCopyrightText: 2026 Alberto P
// SPDX-License-Identifier: MPL-2.0

// wlfilter: a C++ prototype of src/appjail/wlproxy.py, the filtering Wayland proxy. Not shipped: it lives outside the
// wheel and the sdist, and is kept to resume if a real app is shown to lose frames because of the Python proxy
// (docs/decisions/desktop/wayland-proxy.md). It makes the same decisions, prints the same lines and takes the same
// arguments:
//
//   wlfilter POLICY LISTEN_FD UPSTREAM CLOSE_FD READY_FD
//
// and, for tests/test_wlproxy.py, which runs both filters over the same streams:
//
//   wlfilter --streams POLICY < records > records
//
// where a record is a direction byte ('C' from the client, 'S' from the compositor), a 32-bit length and the bytes;
// the output has a record per input record with the bytes forwarded, and an 'X' record with the reason when the
// connection would close.

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <iostream>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include <fcntl.h>
#include <malloc.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

namespace {

constexpr uint32_t DISPLAY_ID = 1;
constexpr uint32_t MAX_SIZE = 0xFFFC;
constexpr uint32_t MAX_CLIENT_ID = 0xFEFFFFFF;
constexpr int MAX_FDS = 28;
constexpr size_t MAX_HELD_FDS = 4 * MAX_FDS;
constexpr size_t MAX_QUEUED = 4 * 1024 * 1024;
constexpr size_t MAX_QUEUED_FDS = 256;  // descriptors waiting for a slow peer: they are open in the proxy until sent
constexpr size_t MAX_OBJECTS = 4096;    // registries, gtk_shell1 and gtk_surface1 objects of one connection
constexpr size_t LOG_TEXT = 64;         // characters of a name from the wire that a log line carries
constexpr auto CLOSE_GRACE = std::chrono::seconds(2);  // for the open side of an ended pair; nothing blocks meanwhile
constexpr size_t READ_SIZE = 65536;
constexpr size_t COALESCE = 4096;  // a write of at most this many bytes joins the chunk waiting before it (Side::put)
constexpr uint32_t ERROR_INVALID_OBJECT = 0;

constexpr uint16_t DISPLAY_SYNC = 0, DISPLAY_GET_REGISTRY = 1;
constexpr uint16_t DISPLAY_ERROR = 0, DISPLAY_DELETE_ID = 1;
constexpr uint16_t REGISTRY_BIND = 0;
constexpr uint16_t REGISTRY_GLOBAL = 0, REGISTRY_GLOBAL_REMOVE = 1;
constexpr uint16_t GTK_SHELL_GET_GTK_SURFACE = 0, GTK_SHELL_NOTIFY_LAUNCH = 3;
constexpr uint16_t GTK_SURFACE_PRESENT = 3, GTK_SURFACE_REQUEST_FOCUS = 4;

struct Closed {
    std::string reason;
    std::string error;  // the wl_display.error event to send the client first, if any
};

// Descriptors received and not yet taken by a Side (Side::put empties the list): closed on every way out before that,
// a filter that ends the connection included.
struct Received {
    std::vector<int> fds;
    Received() = default;
    Received(const Received&) = delete;
    Received& operator=(const Received&) = delete;
    ~Received() {
        for (int f : fds) close(f);
    }
};

// -- a JSON reader for the policy only: objects, arrays, strings, integers, booleans ------------------------------------

struct Json {
    enum Type { Null, Bool, Number, String, Array, Object } type = Null;
    bool boolean = false;
    long long number = 0;
    std::string text;
    std::vector<Json> items;
    std::vector<std::pair<std::string, Json>> members;
};

class JsonReader {
  public:
    explicit JsonReader(std::string_view s) : s_(s) {}

    Json document() {
        Json v = value();
        space();
        if (pos_ != s_.size()) fail();
        return v;
    }

  private:
    std::string_view s_;
    size_t pos_ = 0;

    [[noreturn]] void fail() { throw std::runtime_error("the policy is not valid JSON"); }
    void space() {
        while (pos_ < s_.size() && (s_[pos_] == ' ' || s_[pos_] == '\n' || s_[pos_] == '\t' || s_[pos_] == '\r')) ++pos_;
    }
    bool take(std::string_view word) {
        if (s_.substr(pos_, word.size()) != word) return false;
        pos_ += word.size();
        return true;
    }
    std::string string() {
        if (!take("\"")) fail();
        std::string out;
        while (pos_ < s_.size() && s_[pos_] != '"') {
            char c = s_[pos_++];
            if (c != '\\') {
                out += c;
                continue;
            }
            if (pos_ >= s_.size()) fail();
            char e = s_[pos_++];
            if (e == 'u') {
                if (pos_ + 4 > s_.size()) fail();
                unsigned code = std::stoul(std::string(s_.substr(pos_, 4)), nullptr, 16);
                pos_ += 4;
                if (code > 0x7F) fail();  // interface names are ASCII
                out += static_cast<char>(code);
            } else if (e == '"' || e == '\\' || e == '/') {
                out += e;
            } else {
                fail();
            }
        }
        if (!take("\"")) fail();
        return out;
    }
    Json value() {
        space();
        Json v;
        if (pos_ >= s_.size()) fail();
        char c = s_[pos_];
        if (c == '{') {
            ++pos_;
            v.type = Json::Object;
            space();
            if (take("}")) return v;
            do {
                space();
                std::string key = string();
                space();
                if (!take(":")) fail();
                v.members.emplace_back(key, value());
                space();
            } while (take(","));
            if (!take("}")) fail();
        } else if (c == '[') {
            ++pos_;
            v.type = Json::Array;
            space();
            if (take("]")) return v;
            do {
                v.items.push_back(value());
                space();
            } while (take(","));
            if (!take("]")) fail();
        } else if (c == '"') {
            v.type = Json::String;
            v.text = string();
        } else if (take("true")) {
            v.type = Json::Bool;
            v.boolean = true;
        } else if (take("false")) {
            v.type = Json::Bool;
        } else if (c == '-' || (c >= '0' && c <= '9')) {
            size_t end = pos_ + 1;
            while (end < s_.size() && s_[end] >= '0' && s_[end] <= '9') ++end;
            v.type = Json::Number;
            v.number = std::stoll(std::string(s_.substr(pos_, end - pos_)));
            pos_ = end;
        } else {
            fail();
        }
        return v;
    }
};

const Json& member(const Json& object, const std::string& key) {
    for (const auto& [k, v] : object.members)
        if (k == key) return v;
    throw std::runtime_error("the policy has no " + key);
}

// -- the filter, without I/O ----------------------------------------------------------------------------------------

struct Policy {
    std::unordered_set<std::string> allowed;
    std::unordered_map<std::string, uint32_t> caps;
    bool full = false;

    explicit Policy(const Json& data) {
        for (const auto& item : member(data, "allowed").items) allowed.insert(item.text);
        for (const auto& [name, cap] : member(data, "caps").members) caps[name] = static_cast<uint32_t>(cap.number);
        full = member(data, "full").boolean;
    }

    uint32_t shown(const std::string& interface, uint32_t version) const {
        if (!full && !allowed.count(interface)) return 0;
        auto cap = caps.find(interface);
        return cap == caps.end() ? version : std::min(version, cap->second);
    }
};

void put32(std::string& out, uint32_t value) { out.append(reinterpret_cast<const char*>(&value), 4); }

// A name from the wire, fit for a log line: printable ASCII only (an app chooses it), at most LOG_TEXT characters.
std::string shorten(const std::string& text) {
    std::string out;
    for (size_t i = 0; i < text.size() && i <= LOG_TEXT; ++i) out += (text[i] >= ' ' && text[i] <= '~') ? text[i] : '?';
    if (out.size() > LOG_TEXT) out = out.substr(0, LOG_TEXT - 3) + "...";
    return out;
}

std::string wire_string(const std::string& text) {
    std::string out;
    put32(out, static_cast<uint32_t>(text.size() + 1));
    out += text;
    out += '\0';
    out.append((4 - (text.size() + 1) % 4) % 4, '\0');
    return out;
}

std::string message(uint32_t obj, uint16_t opcode, const std::string& payload) {
    std::string out;
    put32(out, obj);
    put32(out, (static_cast<uint32_t>(8 + payload.size()) << 16) | opcode);
    return out + payload;
}

class Filter {
  public:
    using Log = std::function<void(const char*, const std::string&)>;

    Filter(const Policy& policy, Log log) : policy_(policy), log_(std::move(log)) {}

    std::string requests(std::string_view data) { return frames(data, true); }
    std::string events(std::string_view data) { return frames(data, false); }

  private:
    enum Kind : uint8_t { None, Registry, GtkShell, GtkSurface };
    enum Verdict { Keep, Drop, Replace };

    const Policy& policy_;
    Log log_;
    std::unordered_map<uint32_t, Kind> kinds_;
    std::unordered_map<uint32_t, std::pair<std::string, uint32_t>> shown_;
    std::unordered_set<std::string> hidden_;
    std::string buf_[2];  // [1]: from the client
    std::string replacement_;

    static uint32_t u32(std::string_view body, size_t& pos) {
        if (pos + 4 > body.size()) throw Closed{"a message is shorter than its arguments", ""};
        uint32_t value;
        std::memcpy(&value, body.data() + pos, 4);
        pos += 4;
        return value;
    }

    static std::string str(std::string_view body, size_t& pos) {
        uint32_t n = u32(body, pos);
        size_t end = pos + n + (4 - n % 4) % 4;
        if (n == 0 || end > body.size() || body[pos + n - 1] != 0 || std::memchr(body.data() + pos, 0, n - 1))
            throw Closed{"a malformed string", ""};
        std::string text(body.substr(pos, n - 1));
        for (unsigned char c : text)
            if (c > 0x7F) throw Closed{"an interface name that is not ASCII", ""};
        pos = end;
        return text;
    }

    static uint32_t new_id(std::string_view body, size_t& pos) {
        uint32_t value = u32(body, pos);
        if (!(1 < value && value <= MAX_CLIENT_ID)) throw Closed{"a new object id out of the client's range", ""};
        return value;
    }

    Kind kind(uint32_t obj) const {
        auto it = kinds_.find(obj);
        return it == kinds_.end() ? None : it->second;
    }

    std::string frames(std::string_view data, bool from_client) {
        std::string& buf = buf_[from_client];
        buf.append(data);
        std::string out;
        size_t pos = 0, start = 0;  // buf[start:pos] is a run of messages forwarded as they are
        while (buf.size() - pos >= 8) {
            uint32_t obj, word;
            std::memcpy(&obj, buf.data() + pos, 4);
            std::memcpy(&word, buf.data() + pos + 4, 4);
            uint32_t size = word >> 16;
            if (size < 8 || size % 4 || size > MAX_SIZE) throw Closed{"a message of size " + std::to_string(size), ""};
            if (obj == 0) throw Closed{"a message to object 0", ""};
            if (buf.size() - pos < size) break;
            if (obj == DISPLAY_ID || kinds_.count(obj)) {
                std::string_view body(buf.data() + pos + 8, size - 8);
                uint16_t opcode = word & 0xFFFF;
                Verdict v = from_client ? request(obj, opcode, body) : event(obj, opcode, body);
                if (v != Keep) {
                    out.append(buf, start, pos - start);
                    if (v == Replace) out += replacement_;
                    start = pos + size;
                }
            }
            pos += size;
        }
        out.append(buf, start, pos - start);
        buf.erase(0, pos);
        if (buf.size() > MAX_SIZE) throw Closed{"a message larger than the wire allows", ""};
        return out;
    }

    Verdict request(uint32_t obj, uint16_t opcode, std::string_view body) {
        Kind k = kind(obj);
        size_t pos = 0;
        if (obj == DISPLAY_ID) {
            if (opcode == DISPLAY_GET_REGISTRY) track(new_id(body, pos), Registry);
        } else if (k == Registry && opcode == REGISTRY_BIND) {
            bind(obj, body);
        } else if (k == GtkShell && opcode == GTK_SHELL_GET_GTK_SURFACE) {
            track(new_id(body, pos), GtkSurface);
        }
        const char* filtered = nullptr;
        if (k == GtkShell && opcode == GTK_SHELL_NOTIFY_LAUNCH) filtered = "gtk_shell1.notify_launch";
        if (k == GtkSurface && opcode == GTK_SURFACE_PRESENT) filtered = "gtk_surface1.present";
        if (k == GtkSurface && opcode == GTK_SURFACE_REQUEST_FOCUS) filtered = "gtk_surface1.request_focus";
        if (filtered) {
            log_("debug", std::string("dropped ") + filtered);
            return Drop;
        }
        return Keep;
    }

    void track(uint32_t id, Kind kind) {
        // a live id given again would change what the filter takes it for (a registry unfiltered)
        if (kinds_.count(id)) throw Closed{"the app reused the live object id " + std::to_string(id), ""};
        kinds_[id] = kind;
        if (kinds_.size() > MAX_OBJECTS)  // the table must not grow with what an app sends
            throw Closed{"more than " + std::to_string(MAX_OBJECTS) + " objects of one connection", ""};
    }

    void bind(uint32_t registry, std::string_view body) {
        size_t pos = 0;
        uint32_t name = u32(body, pos);
        std::string interface = str(body, pos);
        uint32_t version = u32(body, pos);
        uint32_t id = new_id(body, pos);
        auto it = shown_.find(name);
        bool unknown = it == shown_.end() || it->second.first != interface;
        if (unknown || version < 1 || version > it->second.second) {
            std::string what = shorten(interface) + " version " + std::to_string(version);
            std::string reason = unknown ? "the app asked for " + what + ", which appjail did not show it"
                                         : "the app asked for " + what + ", above the version " +
                                               std::to_string(it->second.second) + " appjail showed it";
            std::string payload;
            put32(payload, registry);
            put32(payload, ERROR_INVALID_OBJECT);
            payload += wire_string("appjail: invalid global " + std::to_string(name));
            throw Closed{reason, message(DISPLAY_ID, DISPLAY_ERROR, payload)};
        }
        if (interface == "gtk_shell1") track(id, GtkShell);
    }

    Verdict event(uint32_t obj, uint16_t opcode, std::string_view body) {
        size_t pos = 0;
        if (obj == DISPLAY_ID) {
            if (opcode == DISPLAY_DELETE_ID) kinds_.erase(u32(body, pos));
            return Keep;
        }
        if (kind(obj) != Registry) return Keep;
        if (opcode == REGISTRY_GLOBAL) {
            uint32_t name = u32(body, pos);
            std::string interface = str(body, pos);
            uint32_t version = u32(body, pos);
            uint32_t shown = policy_.shown(interface, version);
            if (!shown) {
                if (hidden_.insert(interface).second) log_("debug", "hidden " + shorten(interface));
                return Drop;
            }
            auto it = shown_.find(name);
            if (it != shown_.end() && it->second != std::make_pair(interface, shown))
                throw Closed{"the compositor announced one global name twice", ""};
            shown_[name] = {interface, shown};
            if (shown == version) return Keep;
            log_("debug", "capped " + shorten(interface) + " at version " + std::to_string(shown) + " (the compositor offers " +
                              std::to_string(version) + ")");
            std::string payload;
            put32(payload, name);
            payload += wire_string(interface);
            put32(payload, shown);
            replacement_ = message(obj, REGISTRY_GLOBAL, payload);
            return Replace;
        }
        if (opcode == REGISTRY_GLOBAL_REMOVE) return shown_.count(u32(body, pos)) ? Keep : Drop;
        return Keep;
    }
};

void log_line(const char* level, const std::string& text) {
    std::string line = std::string(level) + ": " + text + "\n";
    ssize_t ignored = write(2, line.data(), line.size());
    (void)ignored;
}

// -- the proxy process ----------------------------------------------------------------------------------------------

struct Chunk {
    std::string data;
    std::vector<int> fds;
    size_t sent = 0;
};

struct Side {
    int fd = -1;
    std::deque<Chunk> queue;
    size_t queued = 0;      // bytes waiting
    size_t queued_fds = 0;  // descriptors waiting: they are open in the proxy until they are sent
    std::vector<int> held;
    uint32_t events = 0;  // what epoll watches now; 0: not registered

    // Small writes join the chunk before them (when no descriptor starts a new one), so a peer that sends a message at a
    // time cannot make the queue cost many times its bytes.
    void put(std::string data, std::vector<int>& fds) {
        held.insert(held.end(), fds.begin(), fds.end());
        fds.clear();
        if (data.empty()) return;
        queued += data.size();
        if (held.empty() && data.size() <= COALESCE && !queue.empty() && queue.back().data.size() < READ_SIZE) {
            queue.back().data += data;
            return;
        }
        queued_fds += held.size();
        queue.push_back(Chunk{std::move(data), std::move(held), 0});
        held.clear();
    }

    // Too much waits for this side's peer to be read from.
    bool full() const { return queued > MAX_QUEUED || queued_fds > MAX_QUEUED_FDS; }

    // Write what the socket takes now; false when the peer is gone.
    bool flush() {
        while (!queue.empty()) {
            Chunk& c = queue.front();
            iovec iov{c.data.data() + c.sent, c.data.size() - c.sent};
            msghdr msg{};
            msg.msg_iov = &iov;
            msg.msg_iovlen = 1;
            // a chunk carries the held fds and those of one read: at most MAX_HELD_FDS + MAX_FDS before the limit closes
            alignas(cmsghdr) char control[CMSG_SPACE(sizeof(int) * (MAX_HELD_FDS + MAX_FDS))];
            if (!c.fds.empty()) {
                msg.msg_control = control;
                msg.msg_controllen = CMSG_SPACE(sizeof(int) * c.fds.size());
                cmsghdr* cm = CMSG_FIRSTHDR(&msg);
                cm->cmsg_level = SOL_SOCKET;
                cm->cmsg_type = SCM_RIGHTS;
                cm->cmsg_len = CMSG_LEN(sizeof(int) * c.fds.size());
                std::memcpy(CMSG_DATA(cm), c.fds.data(), sizeof(int) * c.fds.size());
            }
            ssize_t n = sendmsg(fd, &msg, MSG_NOSIGNAL | MSG_DONTWAIT);
            if (n < 0) {
                if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) return true;
                return false;
            }
            for (int f : c.fds) close(f);
            queued_fds -= c.fds.size();
            c.fds.clear();
            queued -= static_cast<size_t>(n);
            c.sent += static_cast<size_t>(n);
            if (c.sent < c.data.size()) return true;
            queue.pop_front();
        }
        return true;
    }

    void close_all() {
        for (int f : held) close(f);
        for (auto& c : queue)
            for (int f : c.fds) close(f);
        held.clear();
        queue.clear();
        queued = queued_fds = 0;
        if (fd >= 0) close(fd);
        fd = -1;
    }
};

struct Pair;

struct Endpoint {
    Pair* pair;
    bool client;
};

struct Pair {
    Side client, upstream;
    Filter filter;
    Endpoint client_end{this, true}, upstream_end{this, false};
    bool dead = false;
    // once the pair ends: the side still open, which gets what waits for it until the deadline
    Side* draining = nullptr;
    std::chrono::steady_clock::time_point deadline{};

    Pair(int c, int u, const Policy& policy) : filter(policy, log_line) {
        client.fd = c;
        upstream.fd = u;
    }
    Side& side(bool is_client) { return is_client ? client : upstream; }
};

class Proxy {
  public:
    Proxy(int listener, std::string upstream, const Policy& policy)
        : listener_(listener),
          upstream_(std::move(upstream)),
          policy_(policy),
          epoll_(epoll_create1(EPOLL_CLOEXEC)),
          spare_(socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0)) {}

    // Watch the listener and the close pipe; false when that fails. Before the proxy says it is ready, so a failure here
    // is a failed start and not a proxy that exits once the caller relies on it.
    bool start(int close_fd) {
        close_fd_ = close_fd;
        if (epoll_ < 0) return false;
        fcntl(listener_, F_SETFL, fcntl(listener_, F_GETFL) | O_NONBLOCK);
        return add(listener_, &listener_) && add(close_fd_, &close_fd_);
    }

    int serve() {
        epoll_event events[64];
        for (;;) {
            int timeout = -1;
            auto now = std::chrono::steady_clock::now();
            if (ending_ > 0) {  // only a proxy with ended pairs still waiting needs a deadline: never walk the others
                for (auto& p : pairs_) {
                    if (p->dead || !p->draining) continue;
                    long long left = std::chrono::duration_cast<std::chrono::milliseconds>(p->deadline - now).count() + 1;
                    int ms = static_cast<int>(std::max(0LL, left));
                    timeout = timeout < 0 ? ms : std::min(timeout, ms);
                }
            }
            int n = epoll_wait(epoll_, events, 64, timeout);
            if (n < 0) {
                if (errno == EINTR) continue;
                return 1;
            }
            for (int i = 0; i < n; ++i) {
                void* tag = events[i].data.ptr;
                if (tag == &close_fd_) return 0;
                if (tag == &listener_) {
                    accept_one();
                    continue;
                }
                auto* end = static_cast<Endpoint*>(tag);
                if (end->pair->dead) continue;
                try {
                    ready(*end->pair, end->client, events[i].events);
                } catch (const std::exception& e) {
                    drop(*end->pair, std::string("the proxy failed on it (") + e.what() + ")", "");
                }
            }
            if (ending_ > 0) {
                now = std::chrono::steady_clock::now();
                for (auto& p : pairs_)
                    if (!p->dead && p->draining && p->deadline <= now) drop(*p, "", "");  // it did not read in time
            }
            if (reap_) {
                reap_ = false;
                pairs_.erase(std::remove_if(pairs_.begin(), pairs_.end(), [](const auto& p) { return p->dead; }), pairs_.end());
                // The queues of a busy connection can hold megabytes; once nothing is connected, give the pages back.
                if (pairs_.empty()) malloc_trim(0);
            }
        }
    }

  private:
    int listener_;
    std::string upstream_;
    const Policy& policy_;
    int epoll_;
    int close_fd_ = -1;
    int spare_;                // one descriptor kept free to refuse connections with when the process runs out
    bool starved_ = false;
    size_t ending_ = 0;        // pairs that ended and are still taking what waits for them
    bool reap_ = false;        // a pair ended since the last sweep of pairs_
    std::vector<std::unique_ptr<Pair>> pairs_;

    bool add(int fd, void* tag) {
        epoll_event ev{};
        ev.events = EPOLLIN;
        ev.data.ptr = tag;
        return epoll_ctl(epoll_, EPOLL_CTL_ADD, fd, &ev) == 0;
    }

    // No descriptor to give. One connection is accepted and closed (`accepted`, or the next one in the queue, taking the
    // spare descriptor for it), so the listener does not stay readable and the loop spin while it lasts.
    void starve(int accepted = -1) {
        if (accepted >= 0) {
            close(accepted);
        } else {
            if (spare_ >= 0) close(spare_);
            spare_ = -1;
            int refused = accept4(listener_, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
            if (refused >= 0) close(refused);
            spare_ = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        }
        if (!starved_) {  // once for as long as it lasts
            starved_ = true;
            log_line("warning", "out of file descriptors: connections of the app are refused until some end");
        }
    }

    void accept_one() {
        int client = accept4(listener_, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
        if (client < 0) {
            if (errno == EMFILE || errno == ENFILE) {
                starve();
            } else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                log_line("warning", std::string("a connection of the app was not taken: ") + std::strerror(errno));
            }
            return;
        }
        int up = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (up < 0) {
            if (errno == EMFILE || errno == ENFILE) {
                starve(client);
            } else {
                log_line("warning", std::string("no socket for the compositor: ") + std::strerror(errno));
                close(client);
            }
            return;
        }
        starved_ = false;
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        if (upstream_.size() >= sizeof(addr.sun_path)) {
            log_line("warning", "the compositor's socket path is too long");
            close(up);
            close(client);
            return;
        }
        std::memcpy(addr.sun_path, upstream_.c_str(), upstream_.size() + 1);
        // before connect: a full compositor queue refuses this one (EAGAIN), and never stalls every other connection
        fcntl(up, F_SETFL, fcntl(up, F_GETFL) | O_NONBLOCK);
        if (connect(up, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
            log_line("warning", std::string("the compositor refused a connection: ") + std::strerror(errno));
            close(up);
            close(client);
            return;
        }
        pairs_.push_back(std::make_unique<Pair>(client, up, policy_));
        watch(*pairs_.back());
    }

    void unwatch(Side& s) {
        if (s.events && s.fd >= 0) epoll_ctl(epoll_, EPOLL_CTL_DEL, s.fd, nullptr);
        s.events = 0;
    }

    void watch(Pair& p) {
        for (bool is_client : {true, false}) {
            Side& s = p.side(is_client);
            Side& peer = p.side(!is_client);
            if (s.fd < 0) continue;
            uint32_t want;
            if (p.draining) {  // an ended pair: only the open side, and only to write
                if (&s != p.draining) continue;
                want = s.queue.empty() ? 0u : static_cast<uint32_t>(EPOLLOUT);
            } else {
                want = (peer.full() ? 0u : static_cast<uint32_t>(EPOLLIN)) |
                       (s.queue.empty() ? 0u : static_cast<uint32_t>(EPOLLOUT));
            }
            if (want == s.events) continue;
            epoll_event ev{};
            ev.events = want;
            ev.data.ptr = is_client ? &p.client_end : &p.upstream_end;
            int op = !s.events ? EPOLL_CTL_ADD : (want ? EPOLL_CTL_MOD : EPOLL_CTL_DEL);
            if (epoll_ctl(epoll_, op, s.fd, &ev) != 0) {  // not watched as asked: it would stay open, never served
                return drop(p, std::string("the proxy could not watch it: ") + std::strerror(errno), "");
            }
            s.events = want;
        }
    }

    // End a pair. With an error (a refused client): the compositor's end closes now, and the client gets the error after
    // what waits for it, as long as it reads within CLOSE_GRACE.
    void drop(Pair& p, const std::string& reason, const std::string& error) {
        if (p.dead) return;
        if (!reason.empty()) log_line("warning", "closed a Wayland connection of the app: " + reason);
        if (!error.empty() && !p.draining) {
            for (int f : p.client.held) close(f);  // descriptors of an event still incomplete: the error must not carry them
            p.client.held.clear();
            std::vector<int> none;
            p.client.put(error, none);
            return finish(p, true, false);  // the error is the last thing the client gets
        }
        for (bool is_client : {true, false}) {
            Side& s = p.side(is_client);
            unwatch(s);
            s.close_all();
        }
        if (p.draining) --ending_;
        p.dead = true;
        reap_ = true;
    }

    // The other side has closed, or must: close it, and let the kept side take what waits for it, without blocking
    // anyone, for CLOSE_GRACE at most.
    // salvage: first read what the other side sent before it went (not when the proxy ends the pair itself).
    void finish(Pair& p, bool keep_client, bool salvage_first = true) {
        Side& keep = p.side(keep_client);
        Side& gone = p.side(!keep_client);
        unwatch(gone);
        if (salvage_first) salvage(p, !keep_client);
        gone.close_all();
        if (!keep.flush() || keep.queue.empty()) return drop(p, "", "");
        p.draining = &keep;
        ++ending_;
        p.deadline = std::chrono::steady_clock::now() + CLOSE_GRACE;
        watch(p);
    }

    static constexpr ssize_t AGAIN = -2;

    // One read: the bytes (0 at the end, AGAIN when nothing is there now) and the descriptors that came with them.
    static ssize_t read_side(int fd, char* data, std::vector<int>& fds) {
        alignas(cmsghdr) char control[CMSG_SPACE(sizeof(int) * MAX_FDS)];
        iovec iov{data, READ_SIZE};
        msghdr msg{};
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;
        msg.msg_control = control;
        msg.msg_controllen = sizeof(control);
        ssize_t n = recvmsg(fd, &msg, MSG_CMSG_CLOEXEC | MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) return AGAIN;
        if (n < 0) return 0;
        for (cmsghdr* cm = CMSG_FIRSTHDR(&msg); cm; cm = CMSG_NXTHDR(&msg, cm)) {
            if (cm->cmsg_level != SOL_SOCKET || cm->cmsg_type != SCM_RIGHTS) continue;
            size_t count = (cm->cmsg_len - CMSG_LEN(0)) / sizeof(int);
            const unsigned char* raw = CMSG_DATA(cm);
            for (size_t i = 0; i < count; ++i) {
                int f;
                std::memcpy(&f, raw + i * sizeof(int), sizeof(int));
                fds.push_back(f);
            }
        }
        if (msg.msg_flags & MSG_CTRUNC) {
            for (int f : fds) close(f);
            fds.clear();
            throw Closed{"more file descriptors in one batch than the protocol allows", ""};
        }
        return n;
    }

    // What `gone` sent before it went (a compositor's protocol error, then its close) may still wait unread when writing
    // to it fails: read it, filtered as ever, for `keep`. At most MAX_QUEUED bytes; a malformed message ends it.
    void salvage(Pair& p, bool gone_is_client) {
        Side& gone = p.side(gone_is_client);
        Side& keep = p.side(!gone_is_client);
        if (gone.fd < 0) return;
        size_t total = 0;
        try {
            while (total <= MAX_QUEUED) {
                char data[READ_SIZE];
                Received received;
                ssize_t n = read_side(gone.fd, data, received.fds);
                if (n <= 0) return;
                total += static_cast<size_t>(n);
                std::string_view got(data, static_cast<size_t>(n));
                keep.put(gone_is_client ? p.filter.requests(got) : p.filter.events(got), received.fds);
                // put moves held descriptors to the queue: both counts bound what salvage keeps open
                if (keep.held.size() > MAX_HELD_FDS || keep.queued_fds > MAX_QUEUED_FDS) return;
            }
        } catch (const Closed&) {
        }
    }

    void ready(Pair& p, bool is_client, uint32_t mask) {
        Side& s = p.side(is_client);
        Side& peer = p.side(!is_client);
        if (p.draining) {
            if (&s != p.draining) return;  // an event of the side already closed, from the same batch
            // the grace bounds when the proxy writes, not only when it closes
            if (std::chrono::steady_clock::now() >= p.deadline) return drop(p, "", "");
            if (!s.flush() || s.queue.empty()) return drop(p, "", "");
            return watch(p);
        }
        try {
            // a side that cannot be written to is gone: the other still gets what waits for it
            if ((mask & EPOLLOUT) && !s.flush()) return finish(p, !is_client);
            if (mask & (EPOLLIN | EPOLLHUP | EPOLLERR)) {
                char data[READ_SIZE];
                Received received;
                ssize_t n = read_side(s.fd, data, received.fds);
                if (n == AGAIN) return;
                if (n <= 0 && received.fds.empty())  // closed: what the other side was sent still reaches it, then it closes too
                    return finish(p, !is_client);
                std::string_view got(data, static_cast<size_t>(n > 0 ? n : 0));
                std::string filtered = is_client ? p.filter.requests(got) : p.filter.events(got);
                peer.put(std::move(filtered), received.fds);
                if (peer.held.size() > MAX_HELD_FDS) throw Closed{"file descriptors without a message to carry them", ""};
                // the other side is gone (a compositor that posted an error and closed): this one still gets what
                // waits for it, the error first of all
                if (!peer.flush()) return finish(p, is_client);
            }
        } catch (const Closed& c) {
            return drop(p, c.reason, c.error);
        }
        watch(p);
    }
};

// -- the stream mode of the tests -------------------------------------------------------------------------------------

bool read_exact(std::istream& in, char* out, size_t n) { return static_cast<bool>(in.read(out, static_cast<std::streamsize>(n))); }

void write_record(char direction, const std::string& data) {
    uint32_t n = static_cast<uint32_t>(data.size());
    std::cout.put(direction);
    std::cout.write(reinterpret_cast<const char*>(&n), 4);
    std::cout.write(data.data(), static_cast<std::streamsize>(n));
}

int streams(const Policy& policy) {
    Filter filter(policy, [](const char*, const std::string&) {});
    char direction;
    while (std::cin.get(direction)) {
        uint32_t n;
        if (!read_exact(std::cin, reinterpret_cast<char*>(&n), 4)) return 2;
        std::string data(n, '\0');
        if (n && !read_exact(std::cin, data.data(), n)) return 2;
        try {
            write_record(direction, direction == 'C' ? filter.requests(data) : filter.events(data));
        } catch (const Closed& c) {
            write_record('X', c.reason);
            break;
        }
    }
    std::cout.flush();
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 3 && std::string(argv[1]) == "--streams") {
            Json data = JsonReader(argv[2]).document();
            Policy policy(data);
            return streams(policy);
        }
        if (argc != 6) {
            std::cerr << "usage: wlfilter POLICY LISTEN_FD UPSTREAM CLOSE_FD READY_FD | wlfilter --streams POLICY\n";
            return 2;
        }
        Json data = JsonReader(argv[1]).document();
        Policy policy(data);
        int listener = std::atoi(argv[2]), close_fd = std::atoi(argv[4]), ready_fd = std::atoi(argv[5]);
        // a log line written after appjail stopped reading stderr fails with EPIPE instead of ending every connection
        std::signal(SIGPIPE, SIG_IGN);
        Proxy proxy(listener, argv[3], policy);
        if (!proxy.start(close_fd)) {  // no ready byte: the caller reports a failed start
            std::cerr << "wlfilter: cannot watch the listener: " << std::strerror(errno) << "\n";
            return 1;
        }
        if (write(ready_fd, "1", 1) != 1) return 1;
        close(ready_fd);
        return proxy.serve();
    } catch (const std::exception& e) {
        std::cerr << "wlfilter: " << e.what() << "\n";
        return 1;
    }
}
