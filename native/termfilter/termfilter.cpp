// SPDX-FileCopyrightText: 2026 Alberto P
// SPDX-License-Identifier: MPL-2.0

// termfilter: a C++ prototype of the pump in src/appjail/termfilter.py, which keeps what an app prints from acting on
// your terminal. Not shipped: it lives outside the wheel and the sdist, and is kept to resume if the Python pump is
// shown to hold an app back (docs/decisions/isolation/terminal-output.md). It reads standard input and writes standard
// output the same bytes the Python pump writes to the same input: lines with every escape sequence and control
// character removed, a carriage return or a carriage return and line feed ending a line, a line with no end cut at
// MAX_LINE characters.
//
//   termfilter [--chunk BYTES] [--max-line CHARACTERS] [--status-fd FD]
//
// --chunk is what one read takes (termfilter.CHUNK, 65536), --max-line the longest line held (MAX_LINE, 65536); the
// tests make both small. With --status-fd, "1\n" is written to that descriptor at the end when an escape sequence was
// seen and "0\n" when not (what `Terminal.saw_escape` tells the runner).
//
// The rules are those of textsafe.py (the `_ESC` and `_CTRL` expressions), written out by hand over code points, and
// of codecs' incremental UTF-8 decoder with errors="replace" (one U+FFFD for each maximal ill-formed subpart). A write
// that fails is ignored and the reading goes on, so the app is never blocked on a full pipe.

#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include <unistd.h>

namespace {

using u32 = char32_t;
using Text = std::u32string;

constexpr u32 ESC = 0x1b, BEL = 0x07, CSI8 = 0x9b, ST8 = 0x9c, REPLACEMENT = 0xfffd;

// -- decoding ----------------------------------------------------------------------------------------------------

// The incremental UTF-8 decoder of the Unicode standard (table 3-7): a byte that cannot continue a sequence ends it
// with one U+FFFD and is read again as the start of the next, which is what Python does with errors="replace".
class Utf8 {
public:
    void feed(const unsigned char *p, size_t n, Text &out) {
        for (size_t i = 0; i < n; i++) {
            unsigned char b = p[i];
            for (;;) {
                if (needed_ == 0) {
                    if (b <= 0x7f) out.push_back(b);
                    else if (b >= 0xc2 && b <= 0xdf) start(1, b & 0x1f);
                    else if (b >= 0xe0 && b <= 0xef) {
                        if (b == 0xe0) lo_ = 0xa0;
                        if (b == 0xed) hi_ = 0x9f;
                        start(2, b & 0x0f);
                    } else if (b >= 0xf0 && b <= 0xf4) {
                        if (b == 0xf0) lo_ = 0x90;
                        if (b == 0xf4) hi_ = 0x8f;
                        start(3, b & 0x07);
                    } else out.push_back(REPLACEMENT);
                } else if (b < lo_ || b > hi_) {
                    reset();
                    out.push_back(REPLACEMENT);
                    continue;  // the byte starts something else
                } else {
                    lo_ = 0x80;
                    hi_ = 0xbf;
                    cp_ = (cp_ << 6) | (b & 0x3f);
                    if (++seen_ == needed_) {
                        out.push_back(cp_);
                        reset();
                    }
                }
                break;
            }
        }
    }

    void finish(Text &out) {  // the stream ended inside a sequence
        if (needed_) out.push_back(REPLACEMENT);
        reset();
    }

private:
    void start(int needed, u32 cp) {
        needed_ = needed;
        cp_ = cp;
    }
    void reset() {
        cp_ = 0;
        needed_ = seen_ = 0;
        lo_ = 0x80;
        hi_ = 0xbf;
    }
    u32 cp_ = 0;
    int needed_ = 0, seen_ = 0;
    unsigned char lo_ = 0x80, hi_ = 0xbf;
};

void encode(u32 c, std::string &out) {
    if (c < 0x80) out.push_back(char(c));
    else if (c < 0x800) {
        out.push_back(char(0xc0 | (c >> 6)));
        out.push_back(char(0x80 | (c & 0x3f)));
    } else if (c < 0x10000) {
        out.push_back(char(0xe0 | (c >> 12)));
        out.push_back(char(0x80 | ((c >> 6) & 0x3f)));
        out.push_back(char(0x80 | (c & 0x3f)));
    } else {
        out.push_back(char(0xf0 | (c >> 18)));
        out.push_back(char(0x80 | ((c >> 12) & 0x3f)));
        out.push_back(char(0x80 | ((c >> 6) & 0x3f)));
        out.push_back(char(0x80 | (c & 0x3f)));
    }
}

// -- textsafe._CTRL ----------------------------------------------------------------------------------------------

struct Range {
    u32 lo, hi;
};

// Sorted, disjoint: C0 controls but tab and line feed, DEL and C1, then what is invisible or spoofs text.
constexpr Range CTRL[] = {
    {0x00, 0x08},     {0x0b, 0x1f},     {0x7f, 0x9f},     {0xad, 0xad},       {0x34f, 0x34f},
    {0x61c, 0x61c},   {0x115f, 0x1160}, {0x17b4, 0x17b5}, {0x180b, 0x180f},   {0x200b, 0x200f},
    {0x2028, 0x202e}, {0x2060, 0x2069}, {0x2800, 0x2800}, {0x3164, 0x3164},   {0xfe00, 0xfe0e},
    {0xfeff, 0xfeff}, {0xffa0, 0xffa0}, {0xfff9, 0xfffb}, {0xe0000, 0xe007f}, {0xe0100, 0xe01ef},
};

bool is_ctrl(u32 c) {
    if (c >= 0x20 && c < 0x7f) return false;  // printable ASCII, nearly all of any output
    for (const Range &r : CTRL) {
        if (c < r.lo) return false;
        if (c <= r.hi) return true;
    }
    return false;
}

// -- textsafe._ESC -----------------------------------------------------------------------------------------------

bool in(u32 c, u32 lo, u32 hi) { return c >= lo && c <= hi; }

// Whether the character starts an escape sequence: every alternative of `_ESC` begins with one of these and matches
// with nothing after it, so a line holds a sequence exactly when it holds one of them (textsafe.has_escape).
bool starts_escape(u32 c) { return c == ESC || c == CSI8 || c == 0x90 || c == 0x98 || in(c, 0x9d, 0x9f); }

// The length of the sequence that begins at s[i], which must satisfy starts_escape; the alternatives are tried in the
// order of the expression, and each takes as much as it can.
size_t sequence(const u32 *s, size_t n, size_t i) {
    size_t j = i + 1;
    auto until = [&](auto stops) {
        while (j < n && !stops(s[j])) j++;
    };
    auto st = [&]() {  // the optional ESC \ that ends a string
        if (j + 1 < n && s[j] == ESC && s[j + 1] == U'\\') j += 2;
    };
    auto csi = [&]() {  // parameters, intermediates, an optional final
        while (j < n && in(s[j], 0x30, 0x3f)) j++;
        while (j < n && in(s[j], 0x20, 0x2f)) j++;
        if (j < n && in(s[j], 0x40, 0x7e)) j++;
    };
    u32 c = s[i];
    if (c == ESC) {
        if (j >= n) return 1;
        u32 d = s[j];
        if (d == U']') {  // OSC, ended by BEL or ESC \ ;
            j++;
            until([](u32 x) { return x == BEL || x == ESC; });
            if (j < n && s[j] == BEL) j++;
            else st();
        } else if (d == U'P' || d == U'X' || d == U'^' || d == U'_') {  // DCS, SOS, PM, APC
            j++;
            until([](u32 x) { return x == ESC; });
            st();
        } else if (d == U'[') {  // CSI
            j++;
            csi();
        } else if (in(d, 0x20, 0x7e)) {  // any other two-byte sequence
            j++;
        }
        return j - i;
    }
    if (c == CSI8) {
        csi();
        return j - i;
    }
    until([](u32 x) { return x == BEL || x == ST8 || x == ESC; });  // 8-bit DCS, SOS, OSC, PM, APC
    if (j < n && (s[j] == BEL || s[j] == ST8)) j++;
    else st();
    return j - i;
}

// -- the pump ----------------------------------------------------------------------------------------------------

class Pump {
public:
    Pump(size_t chunk, size_t max_line, int status_fd) : chunk_(chunk), max_line_(max_line), status_fd_(status_fd) {}

    int run() {
        std::vector<unsigned char> buf(chunk_);
        Text text;
        Utf8 decoder;
        for (;;) {
            ssize_t got = read(0, buf.data(), buf.size());
            if (got < 0 && errno == EINTR) continue;
            if (got <= 0) break;
            decoder.feed(buf.data(), size_t(got), text);
            bool held = !text.empty() && text.back() == U'\r';  // may be the first half of \r\n
            if (held) text.pop_back();
            size_t start = lines(text);
            text.erase(0, start);
            while (text.size() > max_line_) {
                emit(text.data(), max_line_, false);
                text.erase(0, max_line_);
            }
            if (held) text.push_back(U'\r');
            flush();
        }
        decoder.finish(text);
        if (!text.empty()) emit(text.data(), text.size(), true);
        flush();
        if (status_fd_ >= 0) {
            const char *s = saw_escape_ ? "1\n" : "0\n";
            if (write(status_fd_, s, 2) < 0) {
            }
        }
        return 0;
    }

private:
    // Write every complete line of text, where \r\n and a lone \r end a line like \n, and return where the rest begins.
    size_t lines(const Text &text) {
        size_t n = text.size(), from = 0;
        for (size_t i = 0; i < n; i++) {
            u32 c = text[i];
            if (c != U'\n' && c != U'\r') continue;
            emit(text.data() + from, i - from, true);
            if (c == U'\r' && i + 1 < n && text[i + 1] == U'\n') i++;
            from = i + 1;
        }
        return from;
    }

    // One line, cleaned, with its end.
    void emit(const u32 *p, size_t len, bool end) {
        bool plain = true;  // printable ASCII and tabs: nothing to remove
        for (size_t i = 0; i < len; i++)
            if (!(p[i] == U'\t' || in(p[i], 0x20, 0x7e))) {
                plain = false;
                break;
            }
        if (plain) {
            for (size_t i = 0; i < len; i++) out_.push_back(char(p[i]));
        } else {
            Text kept;  // without the escape sequences
            kept.reserve(len);
            for (size_t i = 0; i < len;) {
                if (starts_escape(p[i])) {
                    saw_escape_ = true;
                    i += sequence(p, len, i);
                } else kept.push_back(p[i++]);
            }
            for (u32 c : kept)
                if (!is_ctrl(c)) encode(c, out_);
        }
        if (end) out_.push_back('\n');
        if (out_.size() >= (1u << 20)) flush();
    }

    void flush() {
        size_t done = 0;
        while (done < out_.size()) {
            ssize_t put = write(1, out_.data() + done, out_.size() - done);
            if (put < 0 && errno == EINTR) continue;
            if (put < 0) break;  // the terminal went away: drop this lot and keep reading, the app must never block
            done += size_t(put);
        }
        out_.clear();
    }

    size_t chunk_, max_line_;
    int status_fd_;
    std::string out_;
    bool saw_escape_ = false;
};

bool number(const char *s, long &out) {
    char *end = nullptr;
    errno = 0;
    out = strtol(s, &end, 10);
    return errno == 0 && end != s && *end == 0;
}

}  // namespace

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    long chunk = 65536, max_line = 65536, status_fd = -1;
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        long *target = a == "--chunk" ? &chunk : a == "--max-line" ? &max_line : a == "--status-fd" ? &status_fd : nullptr;
        if (!target || i + 1 >= argc || !number(argv[i + 1], *target) || *target < (target == &status_fd ? 0 : 1)) {
            fprintf(stderr, "usage: termfilter [--chunk BYTES] [--max-line CHARACTERS] [--status-fd FD]\n");
            return 2;
        }
        i++;
    }
    return Pump(size_t(chunk), size_t(max_line), int(status_fd)).run();
}
