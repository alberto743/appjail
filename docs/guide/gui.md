# The window

```sh
sudo apt install python3-tk     # once (Fedora: sudo dnf install python3-tkinter)
appjail-gui
appjail-gui --desktop           # add appjail to your application menu (--remove-desktop takes it out)
```

![The appjail window: the installed apps with their icons, and the selected app's grants and actions](../assets/screenshots/apps-light.png)

The window runs the same commands as the terminal, with the same reviews and questions. It never answers for you.

## The pages

The sidebar has four pages.

- **Apps** lists the installed apps with their icons. Type in the filter box above the list (**Ctrl+F**) to show only
  the apps whose name or source contains the text; double-click an app (or press Return) to run it. The pane beside the
  list shows the selected app's version, source, evidence tier and grants, with its actions in groups: run, run with
  extra access for one run and open a file; permissions and environment variables, and portals; the menu entry and its
  file types; updates and history; reset the app's private home and remove it.
- **Add** installs from GitHub, a URL or a file, with every permission option and limit. Options that do not apply to
  the chosen source are grayed out. The directories, D-Bus names, portals and URL schemes are one list at a time, each
  showing how many entries it has; the app's environment variables have their own list, under the permissions.
- **Search** shows results from the catalogs, and "Add this app…" copies a hit into the Add form. The **Catalogs** card
  opens when you click its title. An empty limit means 20 results, as in the terminal; tick **All** for every match.
- **Tools** has the helpers, the version and the history of all apps.

An amber dot on an icon marks an app for which the last `update` (or **Update all**) saw a newer release it has not
installed yet, usually one waiting out its quarantine; the line under the title counts them. The window does not check
for releases itself: run **Update all** to look again.

An app's icon is the one appjail rewrote from it at `add` or `update`, with or without a menu entry; an app without a
usable icon shows a colored square.

## Running commands

The output of a command is shown in the output pane, which opens when a command runs (**Show output** and **Hide
output** in the status bar), with errors, warnings and notes in their own colors. Every question a command asks appears
as a dialog, with everything the command printed before it (it scrolls when long). The default answer is always No, also
for writing a menu entry, where the terminal defaults to Yes.

If you close the window while a command runs, it stays until the command has finished, and the command's questions, the
open one and later ones, are canceled. Apps started from it run in their own session, so closing the window does not
close them. Searching the catalogs and reading an app's portal grants happen in the background. One search runs at a
time; of those asked for meanwhile, only the newest runs after it.

An app started from the window has no terminal: its output is shown in the pane with the control sequences removed, so
`raw_terminal` (your terminal as it is, for `appjail run` in a terminal) changes nothing there.

## Choices with a warning beside them

- **Open file…** asks whether the app may change the file. The file is bound alone into the jail, read-only unless you
  tick the box.
- Following redirects to private addresses (the LAN and loopback, refused by default) is a check box on the Add page
  (URL sources), in the update dialog and under Catalogs.
- The privileged portals are one check box each, with what the portal lets the app do beside it, on the **Add** page and
  in the permissions editor (they need the `portals` permission). D-Bus names stay free text.

## What only the terminal has

- `--yes`: the window asks, and you answer.
- `run --unfiltered-wayland`, `run --verbose` and `run --raw`: they are for finding a problem from a terminal, or for
  handing yours to an app.
- `appjail verify`, and `--json`.

Every other option has a place in the window: the asset pattern of a GitHub app is a field of the update dialog, and the
appjail-db commit a field under Catalogs.

## Look and size

The window follows the desktop's dark or light preference, read from the Settings portal when it starts (it opens as the
desktop was the last time and changes if the desktop changed since). The **Dark** switch at the bottom of the sidebar
changes it until you close the window.

It opens at 1200x840 (twice that on a desktop at 200 %, following the size of its text), or what the monitor it opens on
allows. From a 1366x768 screen up, nothing in it scrolls, and a wide window puts the Add form in two columns. It works
on screens down to 800x600: where it is short, the Add form and the app's detail pane scroll (the Add… button stays in
view), and where it is narrow, rows of buttons wrap. Drag the divider between the list and the pane beside it to widen
the list for long names. The window remembers its size and the divider when you close it, in
`~/.local/share/appjail/gui.json` (delete the file to go back to the starting size).

Files and folders are chosen in the window's own chooser: places on the left, folders first, AppImages only unless you
pick "All files", **Hidden files** to show dot files.
