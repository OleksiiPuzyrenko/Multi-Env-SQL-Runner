# Messi — Multi-Env SQL Runner

Run one SQL script (or a package of scripts) on several SQL Server and PostgreSQL environments, one after another, from a single window.

*Messi* is the app's nickname (from MESR, Multi-Env SQL Runner): it passes your script through every environment, from DEV up to PROD.


![Messi kicks one script into every environment, from DEV to PROD](ui/images/about.png)

## What you get

*If you get a task to configure something or enable a feature across multiple environments, running the same script by manually switching between connections isn't always convenient. It's easy to miss an environment, and you lose track of which scripts ran where and what the results were.*

- **One click, many environments.** Open the script once, tick the environments (or pick a saved set) and press Run. They run one after another in the order you set, from lower to higher (for example DEV → QA → … → PROD). **Run group** runs a whole group (for example all servers of one product) in one go. No reconnecting between environments, and no running against the wrong window by mistake.
- **One script or a whole package.** Switch to **Multi-script**, add the task's files (or a whole folder, for example `01_schema.sql`, `02_data.sql`, `03_grants.sql`) and set their order. The package runs on DEV first, then QA, and so on: every environment gets all scripts in order before the next one starts. On an error: Retry script, Skip script, Skip environment or Abort.
- **No silent failures.** On an error the run stops and asks Retry / Skip / Abort. Any environment can be marked 🔒 (typically the higher ones) to ask for an extra confirmation before the script runs there. A run that mixes groups (for example two different products) warns you before it starts. You can stop a run at any moment.
- **Results stay visible.** Each environment's messages and result grids stay in their own tab. A re-run clears only the environments it runs on, so you can compare side by side. Close result tabs by hand, or use **Clear all**.
- **The results stay, not just the query.** Every run leaves its own log folder with what each environment returned: every result set as a CSV (all rows, not only the ones shown on screen), the messages and errors, and each environment's status. Next to them: when it ran, who ran it, the exact script (with its SHA-256) and your decisions (retry, skip, 🔒 answers, Stop). Weeks later you can open what PROD returned on that day. SSMS and DataGrip keep at most the text of past queries; the results are gone once the window is closed. **📂 Logs** opens the folder.
- **More convenient than an SSMS multi-server query (Registered Servers).** A multi-server query runs on every server at once and puts all the output into one shared grid and one Messages pane. Here you get a fixed order, stop-and-ask on errors, 🔒 confirmations, results per environment and a log.
- **Free.** Tools for this job exist, but they are usually paid and usually support only one kind of server. This app is free, covers the everyday case, and works with both SQL Server and PostgreSQL.
- **Quick setup.** **Import SSMS…** brings in your Registered Servers (groups included, never passwords). **Test connection** checks a connection before you save it.
- **Logins done right.** Windows auth or SQL logins. Passwords are never written to config or logs: keep one encrypted for your Windows account in Windows Credential Manager, or don't save it at all and it lives only in memory until you close the app.
- **Tabs per engine.** MS SQL and PostgreSQL each get their own tab, environment list and script, so a run never mixes engines, and switching tabs never loses your checks or your script. PostgreSQL (including Aurora) works out of the box, running a script as one transaction or statement by statement.
- **Knows Liquibase.** For a `--liquibase formatted sql` changeset, the PostgreSQL run mode follows its `runInTransaction` / `splitStatements` attributes. Risky combinations get a ⚠ and a question before Run: `splitStatements:false` around several statements, `CREATE INDEX CONCURRENTLY` or `VACUUM` without `runInTransaction:false`, several changesets in one file.
- **Edit right there.** SQL highlighting in SSMS colours. In Multi-script you can open one file of the package for editing in place; unsaved changes are never lost silently.
- **Try it on samples.** [`samples\`](#samples) has ready-made, read-only demo scripts: one script per engine, a 3-file package that fails on purpose on one environment, and Liquibase examples.

## Setup

Messi runs on Windows, macOS and Linux. Everything works the same on all three, with two exceptions:

- **Import SSMS** is Windows-only, since there is no SSMS elsewhere.
- **Windows authentication** works outside Windows only with Kerberos: see [Windows authentication on macOS and Linux](#windows-authentication-on-macos-and-linux).

Linux was checked live in WSL (Ubuntu 24.04). macOS was not run on a real Mac yet, so tell us if something looks wrong there.

**Windows**

1. Install Python 3.10+ and the Microsoft ODBC Driver 17 or 18 for SQL Server.
2. `pip install -r requirements.txt`. Run it again after you update the app: a new version can need a new package (1.3.0 added `tksheet` for the result grids, 2.0.0 added `sv-ttk` for the themes).
3. Start the app: `run.bat` (or `python multi_env_sql_runner.py`). For a desktop shortcut, point it to `run.bat` and give it the icon `multi_env_sql_runner.ico`.

**macOS**

1. Install Python 3.10+ from python.org or Homebrew, including Tk (`brew install python-tk`).
2. Install the ODBC driver: `brew tap microsoft/mssql-release https://github.com/Microsoft/homebrew-mssql-release && brew install msodbcsql18` ([Microsoft's guide](https://learn.microsoft.com/sql/connect/odbc/linux-mac/install-microsoft-odbc-driver-sql-server-macos)).
3. In this folder: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`. Homebrew's Python refuses a global `pip install`, and the launcher uses `.venv` when it exists.
4. Start the app by double-clicking `run.command`. It opens a Terminal window that starts Messi.
   - If the file does not run, make it executable once: `chmod +x run.command`.
   - The first time, macOS may block it. Right-click it and choose **Open**.

**Linux**

1. Install Python with Tk and venv. On Ubuntu or Debian: `sudo apt install python3-tk python3-venv python3-pip unixodbc`.
2. For SQL Server, install the ODBC driver `msodbcsql18` from [Microsoft's package repository](https://learn.microsoft.com/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server).
3. In this folder: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
4. Start the app with `./run.sh`.
   - **Logs**, **Edit config** and **Open full CSV** use `xdg-open` (package `xdg-utils`). In WSL without it, they open with the Windows program for that file.
   - To put it in the applications menu, copy `Messi.desktop` to `~/.local/share/applications/` and replace `/path/to` in it with the folder that holds `Multi-Env-SQL-Runner`.

**Shortcuts on macOS** use Cmd where Windows and Linux use Ctrl, for example Cmd+C. They work in any keyboard layout:

- **In a Latin layout** (German, Romanian, AZERTY, …), the key with the letter counts.
- **In a non-Latin layout** (Russian, Ukrainian, Hebrew, …), the key in the C or A position counts.
- On macOS the second case was not checked on a real Mac. The right-click menu always works.

On the first start, the app copies `config_example.json` to `config.json` and says so in a **First start** message, with the sample environments and the log folder.

- **The log folder** is `%USERPROFILE%\Documents\MessiLogs` by default; on macOS and Linux that is `~/Documents/MessiLogs`.
- **Change them** in the environment editor or with **⚙ Edit config**.
- **`config.json` is local** and not tracked in git.
- **A `config.json` copied from Windows** also works on macOS and Linux:
  - `%USERPROFILE%` means your home folder;
  - folders that do not exist on this machine are skipped.

## Usage

**Tabs**

- The window has one tab per engine: **MS SQL** and, when PostgreSQL is switched on, **PostgreSQL**. Each tab has its own environment list (with its own groups and sets), its own script editor and its own results below. The run buttons are shared.
- **▶ Run selected / Run checked / Run group / Run all** always work on the active tab: its environments and its script (or its script list in Multi-script mode). **Run all** means all environments of that tab. The ▶ in a tree row runs with that tab's script.
- A run clears only the results of the environments it runs on. Results of other environments stay (and so do the other tab's). A re-run environment keeps its place among the result tabs.
- Close a result tab with the **✕** on its title, a middle click on the title, or right-click → **Close**. **Clear all** closes all result tabs of this tab. While a run is going, its environments' result tabs cannot be closed, and Clear all is off. The run log on disk is never affected.
- During a run you can switch tabs, to read or edit the other script and its results; the run keeps writing to its own tab. The running tab's list and script are locked, and a second run can't start until the first ends.
- **Sets** belong to their tab, and **Save as set** saves the tab's check marks. A set that mixes engines (from before tabs) is kept in `config.json` but shown on no tab.
- The last chosen set and the active tab are remembered per tab. **Import SSMS…** is on the MS SQL tab, and the **PostgreSQL:** mode switch shows on the PostgreSQL tab.
- On exit, each script with unsaved changes asks Save / Don't save / Cancel.

**Environments**

- Add, clone, edit, remove and reorder environments with the buttons under the list (`+ ⧉ ✎ − ↑ ↓`).
- **Clone** (⧉) opens the editor with a copy of the highlighted environment: same server, database, user, group and 🔒, named `QA (copy)`. Change what differs (for example the database or the user) and press OK; the copy goes right under the original. The password is not copied: it is kept per server and user, so with the same user a saved password works at once, and with another user it is asked on first connection.
- The order of the list is the run order. DEV should go before PROD.
- Click the ☐ / ☑ column to check environments.
- Set 🔒 in the environment editor to get a Yes / No prompt before the script runs there.
- **Type** in the environment editor (Local, Dev, Low, MF, PreDB, Prod, Other, or none) gives the environment a colour, as SSMS's tab colours do: a square before its name in the list, a square before it in the run's status line, and a bar under its result tab (the selected tab's bar in full colour). The colours are muted to suit the theme. The type is only a colour: 🔒 is set on its own.
- The types and their colours are `env_types` in `config.json`, in the order the editor lists them: `"env_types": {"Local": "#9b6fd6", "Dev": "#3fa34d", "Low": "#e8892b", "MF": "#d86dcd", "PreDB": "#d4c23a", "Prod": "#e03c3c", "Other": "#f6c3a6"}`. Rename, add, remove or recolour them (**Edit config**). A colour that is not `#rrggbb` is ignored with a warning. An environment whose type is no longer listed keeps it, without a colour.

**Authentication**

- Each environment uses **Windows** authentication (the default) or a **SQL login**. Choose it in the environment editor; for a SQL login also fill in **User**.
- The password is never written to `config.json` or the logs. Type it in the editor's **Password** row, or leave it empty and the app asks on the first connection.
  - With **Remember in Windows Credential Manager** ticked, it is kept encrypted for your Windows account. It appears in Windows Credential Manager under `MultiEnvSqlRunner`.
  - On macOS the tick says **Remember in Keychain**. On Linux it says **Remember in the system keyring**, which is GNOME Keyring, KWallet or another Secret Service.
  - Some Linux systems have no keyring: servers without a desktop, minimal installs, WSL. There the tick is off, with a note. To get one, install and unlock a Secret Service, for example `gnome-keyring`.
  - Without the tick, it is kept in memory until you close the app.
- The **Password** row shows whether a password is known for that server and user: "saved in Credential Manager" or "kept until the app closes" (the field is then locked and never shows the password). **Change** takes a new one; leaving the tick off then also removes the old one from Credential Manager. **Forget** removes it from Credential Manager and from memory. Changing the server or user checks again, since the password is stored per server and user.
- **Test connection** uses the password typed in the row; it is saved only when you press OK.
- If the server answers "Login failed", the saved password is forgotten and you are asked again on Retry.

### Windows authentication on macOS and Linux

Outside Windows, Windows authentication to SQL Server works only through Kerberos:

- the machine knows the domain;
- you have a ticket, from `kinit you@DOMAIN`.

This was not tested live. It is off by default; with it off, the environment editor offers only SQL login.

- **To turn it on:** set `"windows_auth_outside_windows": true` in `config.json` with **⚙ Edit config**.
- **With it off**, an environment that uses Windows authentication (for example a config copied from Windows) fails at once, and the message names this setting.
- **With it on**, a failed connection adds a hint about Kerberos and `kinit`.

**Connection security and testing** (environment editor)

- **Encryption:** Optional / Mandatory / Strict, as in SSMS. Mandatory is the default.
- **Trust server certificate.** For new environments it starts from the global `trust_server_certificate`. It is not used with Strict.
- **Host name in certificate**, when you connect by an alias or IP address.
- **Test connection** checks what is in the fields right now, even before you save. The result appears in the dialog: the server, database, login and SQL Server version, or the error (login failed, certificate not trusted, …).

**PostgreSQL**

> The driver is **psycopg 3** (`psycopg[binary]` in `requirements.txt`, license LGPL-3.0). It is used unmodified, as a regular dependency. If psycopg is not installed, the app still starts and says so; MS SQL works as usual.
> To switch PostgreSQL off on a machine, set `MESR_ENABLE_POSTGRES=0` (once: `setx MESR_ENABLE_POSTGRES 0`, then reopen terminals and editors). While it is off, the editor offers only MS SQL; PostgreSQL environments already in `config.json` are kept, but Run and Test connection refuse them.

- In the environment editor, set **Engine** to **PostgreSQL**. The editor then shows **Host**, **Port** (default 5432), **Database**, **User** and **SSL mode** (`disable` … `verify-full`, default `prefer`). The password is asked for on first connection, like for SQL logins.
- The list's columns are **Group / Name**, ☐, **Type**, 🔒, **Server**, **User** (the SQL login or PostgreSQL user, or `Win.Auth`), **Database** and ▶. The engine is the tab's, so the list shows no engine icon. Double-click an environment's name or any of its cells (but ☐ and ▶) to edit it.
- **One type per group, one type per run.** A group holds only MS SQL or only PostgreSQL environments. A run whose targets mix types does not start.
- **Script modes for PostgreSQL** (the **PostgreSQL:** switch next to the run buttons):
  - **Whole script** (default): the script is sent as one request and runs as one transaction. On an error nothing is applied, so Retry is safe.
  - **Statement by statement**: the app splits the script on `;`. Strings, `$$` bodies and comments are respected. Statements then run one by one with autocommit, which is needed for `CREATE INDEX CONCURRENTLY`, `VACUUM` and similar.
  - A line `-- mesr: statement-by-statement` or `-- mesr: whole-script` within the first 5 lines sets the switch, which then shows "(from script)".
  - **Liquibase formatted SQL** (`--liquibase formatted sql` and a `--changeset … splitStatements:… runInTransaction:…` line) sets the mode too, shown as "(from liquibase)". The run mode follows the transaction: `runInTransaction:false` with statements split (the default) runs **statement by statement**; everything else runs as a **whole script**, because Liquibase's default (split, but in one transaction) has the same effect as one request in one transaction. A `-- mesr:` line wins over the changeset.
  - Liquibase warnings (⚠ next to the mode, and a question before Run, default **No**): several changesets in one file (keep one per file; they all run in the careful mode), `splitStatements:false` with several standalone statements (it is meant for one statement with inner `;`, like `DO $$ … $$` or `CREATE FUNCTION … $$ … $$`), and `CREATE INDEX CONCURRENTLY`, `DROP INDEX CONCURRENTLY`, `REINDEX … CONCURRENTLY` or `VACUUM` without `runInTransaction:false`.
  - The run confirmation and `summary.txt` show the type and the mode.
- **Messages and errors:**
  - `RAISE NOTICE` / `WARNING` / `INFO` appear in Messages, as does each statement's status, for example `INSERT 0 3`.
  - Errors show the SQLSTATE, the message, any DETAIL and HINT, and the line in your script.
- **Not supported:** psql meta-commands (`\c`, `\i`, `\set` …) are refused before the run, with their line number.
- **Wrong engine?** A script with `GO` or `USE` lines on PostgreSQL, or with `$$`, `RAISE NOTICE` or plpgsql on MS SQL, asks for confirmation first, with **No** as the default.

**Groups**

- Pick a **Group** in the environment editor (for example `Shop` for one product's servers, `Billing` for a service). To create one, pick **New group…** at the end of the list and type a name; it must be unique (any letter case).
- A group exists while at least one environment is in it. Tip: highlight a folder before **+** and the new environment starts in that group.
- With groups, the list becomes a tree of folders. Environments without a group sit under **(Ungrouped)**. Without any groups, the list stays flat.
- The ☐ / ☑ on a folder checks or clears the whole group; ◩ means some of it is checked. The ▶ on a folder runs the whole group.
- With a folder highlighted, ✎ renames the group, − removes the group (its environments stay, without a group), and ↑ / ↓ move the whole group. With an environment highlighted, ↑ / ↓ move it inside its group.
- The run order is the tree order, top to bottom. Folders you collapse stay collapsed next time.
- A run that mixes groups asks first: "⚠ This run spans several groups", with **No** as the default.

**Import from SSMS**

- **Import SSMS…** (under the environment list) reads your SSMS Registered Servers (`%APPDATA%\Microsoft\SQL Server Management Studio\RegSrvr*.xml`, newest first; **Browse…** picks another file).
- Tick servers or whole SSMS groups and press **Import**. Each server becomes an environment with:
  - its SSMS name, server, group (nested groups become `Parent/Child`) and Windows or SQL login;
  - the encryption and trust settings from SSMS;
  - the database from SSMS, or **Database when SSMS has none**.
- **Not imported:**
  - **Passwords.** A SQL login asks for its password on first connection.
  - **SSMS recent connections**, which are not registered servers.
  - Servers with other authentication types (for example Microsoft Entra).
- If a name already exists, the server is added as `Name (group)`; if that also exists, it is skipped. A summary is shown at the end.

**Sets**

- **Save as set** stores the checked environments: pick one of the tab's sets to replace its environments, or **New set…** and type a name. Set names are shared by both tabs, so a new name must not match any existing set.
- Choosing a set from the drop-down checks its environments.
- **Delete set** removes the chosen set.
- The last chosen set is shown again on the next start. If you change the check marks by hand so they no longer match it, the set is cleared.

**Script**

- Use **New**, **Open…**, **Save** and **Save as…** to manage the script.
- The run always executes the text that is in the editor, saved or not.
- SQL is highlighted with SSMS-like colours (keywords blue, comments green, strings red, `@@` variables pink), in the editor and in the Multi-script preview. Each tab uses its engine's keywords. It is a simple word-level colouring, so a column named like a keyword is coloured too.
- Right-click the SQL (in the editor and in the Multi-script preview) for **Cut**, **Copy**, **Paste**, **Select all**, **Find…** and **Replace…**. The shortcuts Ctrl+X / C / V / A / F / H (Cmd on macOS) work in any keyboard layout, Russian included. In the read-only preview only Copy, Select all and Find are available; Cut, Paste and Replace come back after **✎ Edit**.
- **Find** (Ctrl+F) opens a bar above the text: type a word and every match is highlighted, with `2 of 7` next to it. **Enter** / **▼** go to the next match, **Shift+Enter** / **▲** to the previous one; **Esc** or **✕** closes the bar. The search is plain: any part of a word, upper and lower case alike.
- **Replace** (Ctrl+H, or the **▸** button left of Find, which turns into **▾** and hides the row again) adds a second row: **Replace** changes the current match and goes to the next, **Replace all** changes every match at once, and one Ctrl+Z undoes it. An empty Replace field deletes the matches. During a run you can still find, but not replace.

**Multi-script**

- Each tab has a switch above its script: **Script** (the editor) or **Multi-script** (a list of files). The editor keeps its text while the list is shown. The mode and the list are remembered per tab.
- **Add files…** adds one or more `.sql` files; **Add folder…** adds a folder's `.sql` files (no subfolders). Both add files sorted by name. **↑ / ↓** change the order, **−** removes a file, **✕** clears the list. A file already in the list is not added twice.
- When the list is not empty, **Add folder…** asks: **Replace the list** (the folder's files become the list), **Add to the list** or **Cancel**.
- **Find** under the buttons searches all files of the list (plain, upper and lower case alike): press **Search** or Enter, and the files that contain the text are marked in bold on yellow (the bold stays visible on the selected row), with `3 of 12` next to it. Nothing is hidden, so the order and ↑ / ↓ stay as they are. Pick a marked file and its matches are highlighted in the preview. The marks follow when you add, remove or save files; **Clear** removes them. Ctrl+F in the list jumps to this field. A file being edited is searched as it is on the screen.
- The right side shows the highlighted file, read-only. **✎ Edit** opens it for editing in place, one file per tab at a time; **Save** (or Ctrl+S) writes it, **Close** goes back to read-only. With unsaved changes, picking another file, removing it, clearing the list, switching to Script or closing the window asks Save / Don't save / Cancel; **↑ / ↓** and adding files keep the edit. The app reads every file again when you press Run, so Run with unsaved changes asks too: Save runs the saved file, Don't save runs the file on disk and keeps your changes open.
- A missing file or one that is not UTF-8 is marked ⚠, and the run does not start until you fix or remove it.
- The run goes environment by environment: all scripts on DEV, then all scripts on QA, and so on. Each script gets its own connection, as if you ran the file on its own. 🔒 asks once per environment, before its scripts.
- When a script fails: **Retry script** (that script again from its start), **Skip script** (go on with the next script on this environment — the next scripts run without the skipped one), **Skip environment** (the rest of this environment's scripts are not run; the next environment starts), **Abort**.
- On the PostgreSQL tab each file's `-- mesr:` line sets its mode; files without one use the **PostgreSQL:** switch, marked "(default for files without -- mesr:)". The switch keeps a separate value for Script and for Multi-script mode, so the editor's `-- mesr:` line never changes the list's default (Whole script until you pick another). The list shows the mode of each file.
- Messages show `=== 2/3 02_data.sql ===` before each script, result grids are titled `#2 Result 1`, and the status line shows how far the package got (`QA ✖ 2/3`).



**Run**

- **▶ Run selected** runs the script on the environment highlighted in the list, checked or not (on a highlighted folder: the whole group). The ▶ at the end of each row in the list does the same for that row.
- **▶ Run checked** runs the checked environments, in list order, one at a time.
- **▶ Run group** runs the whole group of the highlighted row: with an environment highlighted, every environment of its group (in list order); with a folder highlighted, that group.
- **▶ Run all** runs every environment of the tab, in list order, one at a time.
- When a batch fails, the app asks **Retry environment / Skip and continue / Abort**.
- **■ Stop** cancels the running query and runs nothing more.
- A transaction left open at the end of the script is rolled back, and the environment is marked FAILED.

**Good to know**

- Start scripts with `SET XACT_ABORT ON`. Without it, statements after an error in the same batch may still run on the server, and the app cannot show their output.
- Retry runs the whole script again from batch 1. Make PROD scripts safe to re-run.
- `PRINT` and `RAISERROR … WITH NOWAIT` messages appear when a statement finishes, not while a long statement is running.
- `sql_variant` values (for example `SERVERPROPERTY(...)`) are shown as text or a number when that is clear; otherwise they appear as `0x…`. Add `CAST(... AS nvarchar(…))` when you need an exact type.

**Window**

- The window size, position, maximized state and the splitters are saved to `config.json` on exit and restored on the next start: the one above the output, and per tab the one between the environment list and the script, and the one between the Multi-script list and its preview (`window.tab_sashes`). A tab you did not open keeps the positions saved before.
- Splitters show as a pale line along the whole border, with a brighter dash in the middle to drag. A drag moves them about 30 times a second, so the panes keep up with the mouse; where you let go is where they stay.
- If `config.json` was edited outside Messi and not picked up yet, closing takes that edit first and adds the window sizes to it.
- So are the column widths of the environment list and the Multi-script list, per tab (`window.column_widths`). Columns keep the width you give them: a wide window leaves space on the right, a narrow one scrolls sideways. A column cannot be made narrower than its starting width.

**Config and logs**

- **⚙ Edit config** (bottom right) opens `config.json` in the editor Windows uses for `.json` files. Save the file and come back to the app window: the changes are picked up at once. If the file has a JSON error, the app says where, keeps the previous settings and does not write to the file until you fix it. The button is disabled during a run; an edit made during a run is picked up when the run ends.
- **📂 Logs** opens the log folder in Explorer (created if missing).
- **Font size** of the editor, the Multi-script preview and Messages: **Ctrl+wheel**, **Ctrl+=** / **Ctrl+−**, **Ctrl+0** for the default, in any of them (Cmd on macOS). It is saved as `editor_font_size` in `config.json` (default `10`, from `6` to `32`); an edit there applies when you come back to the window.
- File dialogs remember four folders: on each tab, one for the editor (**Open…**, **Save as…**) and one for the Multi-script list (**Add files…**, **Add folder…**). They are kept in `last_folders` in `config.json`. Until a dialog has a folder of its own, it starts in `last_script_folder`.

**Output**

- Each environment gets a tab with **Messages** and **Results**. A bar under the tab's name shows the environment's type colour; the selected tab's bar is in full colour (blue for an environment without a type).
- **Many environments.** The status line wraps onto up to 3 lines, breaking only between environments (more lines scroll). When the result tabs do not fit, **◀ ▶** at the right end of the tab row shift them and **▾** lists every environment by its full name (pick one to show its tab); the selected tab is always in view. A name longer than 24 characters is cut with … on its tab.
- **Results** lists every result set in a tree on the left and shows the chosen one on the right. The tree groups results by script (`#2 02_data.sql`) in Multi-script mode. A single script glued from several files is grouped by its source files (the `-- Folder/….sql` comment lines that deploy-script generators write between them); any other script is grouped by batch (`batch 8 · line 40`). Each result shows its row count. The line above the grid says where it came from: `#2 02_data.sql · batch 8 · Result 1`.
- The **filter** above the tree finds a database object name or a comment you use as an anchor (for example `Orders`). It looks in each group's name, its SQL text and its messages. The label then shows where it matched: `#5 0005-….sql · SQL, messages`. While you filter, groups that returned no result set (scripts, glued files or batches) are listed too, marked `(no results)`; select one to see its messages. The filter does not search the data in the results. To find a value there, search the run's CSV files in the log folder (**Logs**, bottom right, opens it), for example with Windows search in that folder or `findstr /s /i "Orders" "<log folder>\<run folder>\*.csv"` (or `grep -ri` on macOS and Linux).
- **Rows in Results** limits the rows shown per grid (default 100). The run log always has every row.
- **Theme** (bottom right, next to About / Edit config / Logs):
  - **System** (the default) follows Windows' app mode (Settings → Personalisation → Colours): Dark or Light, and follows a change when you come back to Messi; on macOS and Linux it means Light.
  - **Light** and **Dark**: the Windows 11-style Sun Valley theme (`sv-ttk`), light or dark grey.
  - **Slate**: like SSMS — a blue-grey frame (`#1b2a3a`) around near-black windows with content (`#1e1e1e`).
  - **Custom**: your colours. The first time you pick it, Messi writes Slate's colours into `config.json` under `custom_theme`; change any of them (**Edit config**, save, come back to Messi) — for example `"custom_theme": {"frame_bg": "#0f2b48", "content_bg": "#1e1e1e", "sql_keyword": "#569CD6", ...}`. The main colours: `frame_bg` (the frame, tab strips, bars), `content_bg` (lists), `text_bg` / `text_fg` (editor, Messages, grid cells), `gutter_bg` / `gutter_fg` (line numbers, grid headers), `sql_keyword` / `sql_comment` / `sql_string` / `sql_sysvar`, `match_bg` / `current_bg` / `found_bg` (search), `list_selected_bg` / `list_selected_fg` (the selected row in a list), `error_fg`, `protected_fg`, `menu_*`; buttons and fields: `button_bg` / `button_hover_bg` / `button_pressed_bg`, `button_border`, `field_bg` / `field_border`, `accent` (the default button's and the focused field's border, the selected tab's bar); tabs: `tab_bg` / `tab_hover_bg` / `tab_selected_bg`. A role missing from your `custom_theme` (for example one added in a later version) takes Slate's colour. A value that is not `#rrggbb` is ignored with a warning.
  - In every theme buttons and input fields have a visible rounded border (the default button of a question and the field with the cursor in the accent colour), and the selected tab — engine tabs, Messages / Results, result sets — is marked with its own background and an accent bar along its bottom edge.
  - The choice is saved in `config.json` (`"theme": "system" | "light" | "dark" | "slate" | "custom"`) and applies at once. In the dark themes the editor, Messages, grids, highlights, menus, questions and messages are dark too, and on Windows the title bar is dark. A right-click menu keeps a thin light border and greyed items keep Windows' own look: Windows draws those. File dialogs (Open, Save as, Add files, Add folder) are Windows' own.
  - Without the `sv-ttk` package (for example after copying a new version without `pip install -r requirements.txt`) Messi still starts, with the old look; the Theme box is off and the status line says `pip install sv-ttk`.
- **Selecting and copying in a result grid**, as in SSMS.
  - **Selecting:**
    - click a cell, or drag over a box of cells;
    - Ctrl+click adds cells or boxes;
    - click a column header for the whole column, or a row number for the whole row;
    - **Ctrl+A** selects everything.
  - **Ctrl+C** copies the selected cells tab-separated; **Ctrl+Shift+C** adds the column headers. Cells scattered over the grid copy as the rows and columns that hold them.
  - Right-click a cell for more (a click outside the selection selects that cell first):
    - **Copy** and **Copy with headers**;
    - **Copy cell**;
    - **Copy column values**: the clicked column, one value per line, for the selected rows (the whole column when one cell is selected);
    - **Copy as IN list**: the same values as `'a', 'b'`, numbers without quotes, no NULLs or repeats, ready for `WHERE x IN (...)`;
    - **Copy as CSV**: the selection with headers;
    - **Open full CSV**: opens that result's file from the run log with the program set for CSV files. It has every row; copying takes only the rows the grid shows.
- **Messages:** right-click for **Copy** and **Select all**.



## Run log

Each run writes `<log_folder>\<YYYY-MM-DD_HHMMSS>_<script>\` containing:

- `summary.txt`: script path or `(unsaved)`, SHA-256, user, machine, times, status per environment and your decisions
- `script.sql`: the exact text that was executed
- `<ENV>_messages.txt`: every message of that environment, by batch (`[batch 3] …`). A batch that printed nothing gets `[batch 3] OK`, so no batch is missing from the list. A `GO 5` batch gets one `OK` line, and only when none of its runs printed anything.
- `<ENV>_result_b<batch>_<n>.csv`: one file per result set

How a CSV name reads:

- `Shop DEV_result_b8_1.csv`: environment `Shop DEV`, batch 8 (the 8th part between `GO`s; in PostgreSQL statement-by-statement mode, the 8th statement), result set 1 of that batch.
- `Shop PROD (eu-west)_s2_result_b8_1.csv`: the same, from script 2 of a Multi-script package.
- Characters Windows does not allow in file names (`< > : " / \ | ? *` and control characters) become `_`; leading and trailing spaces and dots are dropped.
- A name that already exists (a `GO 5` batch, a retry) gets `_2`, `_3`…

A Multi-script run's folder is named `<YYYY-MM-DD_HHMMSS>_multi_<first file>` and holds `scripts\NN_<file>` (the exact text of each script) instead of `script.sql`. `summary.txt` lists the scripts with their paths and SHA-256 and shows each environment's status per script; CSV files are named `<ENV>_s<script>_result_b<batch>_<n>.csv`. With only one file in the list, the run is logged like a Script-mode run (`script.sql`, the file path in `summary.txt`).

The log folder is created when it does not exist. `log_folder` and `last_script_folder` may use environment variables, such as `%USERPROFILE%`. If `log_folder` is empty, logs go to `logs\` next to `multi_env_sql_runner.py`.

## Samples

Read-only scripts in `samples\` to try the app or demo it:

- `MS_SQL_Test.sql`, `PostgreSQL_Test.sql`: server name, a message and 1000 rows (to see the "Rows in Results" limit). The PostgreSQL one explains the `-- mesr:` line.
- `multi-script\MS_SQL\` and `multi-script\PostgreSQL\`: a 3-file package for **Multi-script** (**Add folder…**). Script 2 fails on purpose on one environment, to show the Retry script / Skip script / Skip environment / Abort choice.
- `multi-script\PostgreSQL-liquibase\`: 4 Liquibase changesets for the PostgreSQL tab (temporary tables only): default attributes (whole), `runInTransaction:false` (statement by statement), and two ⚠ cases — `splitStatements:false` around several statements, and `CREATE INDEX CONCURRENTLY` without `runInTransaction:false` (answer Yes at the warning to see it fail).

## Version
The version is in the window title and in **ⓘ About** (bottom right). It lives in `version.py`: a feature release bumps the minor number (1.0.0 → 1.1.0), a fix bumps the patch number (1.1.0 → 1.1.1).

## Manual UI checklist

- [ ] First start without `config.json` creates it from the example and shows the First start message.
- [ ] Add, edit (rename), remove, ↑/↓ and check environments, then restart: everything is kept.
- [ ] Save a set, pick it from the drop-down (it checks the right environments), delete it.
- [ ] New → type → title shows `Untitled*` → Save as → title shows the file name.
- [ ] Open a cp1251 (ANSI) file: you get an error and the editor text does not change.
- [ ] Close with unsaved text: you are asked Yes / No / Cancel, and Cancel keeps the window open.
- [ ] Run on two environments where the first has a bad server name: the failure dialog appears. Skip, and the second runs.
- [ ] Run with a 🔒 environment, answer No: it and every later environment show `—` (NOT_RUN).
- [ ] Run `WAITFOR DELAY '00:01:00'`, press Stop: the environment is CANCELLED and the rest are NOT_RUN.
- [ ] `SELECT TOP 500 * FROM sys.objects` with Rows in Results = 100: the grid shows 100 rows and a note. The CSV in the log has 500.
- [ ] The log folder contains `summary.txt`, `script.sql`, a messages file per environment, and CSVs.
- [ ] While a run is going, the editor, the environment list and Rows in Results are disabled.



## Credits

- PostgreSQL and the Slonik logo are trademarks of the PostgreSQL Community Association, used with permission.
- [Microsoft SQL Server](https://icons8.com/icon/laYYF3dV0Iew/microsoft-sql-server) icon by [Icons8](https://icons8.com).
- The button icons (run, stop, folder, gear, pencil, plus, minus, arrows, cross) are drawn for this app.

