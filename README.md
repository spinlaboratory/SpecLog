# SpecLog

SpecLog records data from connected spectrometer instruments and provides a
desktop monitor for viewing live and historical measurements.

## Quick start

Start the logger:

```text
SpecLogger
```

Open the monitor:

```text
SpecMonitor
```

Keep the logger running while using the monitor. The logger collects and saves
instrument data; the monitor reads and displays those saved measurements.

## Configure SpecLog

Open the configuration editor:

```text
SpecLogger --config
```

The shared configuration is saved at:

```text
C:\Users\Public\LOG_Config\config.cfg
```

Use the section list on the left to select global settings or a device.

### Global settings

The **SETTINGS** section contains options such as:

- Logging interval
- Log-folder location
- CSV export and maximum CSV size

### Device communication

For each device, use the **Communication** tab to configure its connection:

- Enable or disable the device
- Protocol
- Address or COM port
- Baud rate
- Termination
- Other serial communication attributes

### Device commands

Use **Commands > Values** for ordinary measurements. Each command can contain:

- Variable name
- Instrument command
- Display alias
- Unit (optional, for example `unit = K`)
- Minimum and maximum limits
- Expected static value

Use **Commands > Status Indicators** for commands that return status bits.
Click the indicators button to add, remove, reorder, or reverse individual
indicators. The editor calculates `bits` and `bit_static` automatically.

Click **Save** after making changes. The editor validates the configuration and
keeps the previous file as `config.cfg.bak`. Restart the logger and monitor to
apply the updated configuration.

## Acquisition and storage

SpecLogger starts sampling immediately and schedules subsequent samples on a
fixed monotonic clock. For example, a two-second acquisition leaves eight
seconds before the next ten-second deadline. Overruns skip expired deadlines
and record the missed count in `LOG/debug_log.txt`. The logger never invents
readings to fill gaps.

Devices run concurrently. Each instrument's commands run in order on its
connection. Identification runs at connection and recovery. A serial timeout
or incomplete frame closes the suspect connection and schedules a retry.
Malformed values affect only the corresponding measurement. Custom transports
should bound their I/O time and support simultaneous calls on separate handles.

The primary log is `LOG/speclog.sqlite` under `log_folder_location`.
Use a local disk for SQLite. Both SQL access and CSV export work with the
existing configuration. The following options belong in `[SETTINGS]`.

```ini
log_interval = 10
csv_export = True
save_file_size_kb = 1024
limit_hours = 48
```

- `log_interval` is a positive whole number of seconds.
- `csv_export` defaults to True when omitted. Set it to False to keep only
  SQLite and use **Historical Data > Save** for on-demand CSV files.
- `save_file_size_kb` limits each automatic CSV. Set it to zero for daily
  rotation only. The exporter keeps each row intact even if a single row and
  its header exceed the limit. The database has no automatic deletion policy.
- `limit_hours` sets the live buffer capacity based on the sampling interval.
  Older measurements remain available through **Historical Data**.

The logger commits each batch in one transaction before attempting CSV export.
The database uses WAL mode. Use SQLite's backup API for online backups.
If a CSV write fails, retrieve the saved readings through Historical Data.
If SQLite cannot commit, the runner logs the lost sample and tries again at
the next interval. Check available disk space regularly.

### Database tables

| Table | Contents |
| --- | --- |
| `devices` | Device name, current protocol and address |
| `channels` | Device ID, variable name, current alias and unit |
| `batches` | Sample ID, UTC start time in Unix milliseconds and local chart time |
| `measurements` | Batch ID, channel ID, UTC batch timestamp, numeric value, original display text, quality and warning level |
| `exports` | CSV filenames and column layouts used to avoid counting the same samples twice |

Measurement quality is `ok`, `timeout`, `disconnected`, `invalid_response`,
`disabled` or `error`. Unavailable values are SQL NULL and appear as `nan` in
CSV. Warning levels 0, 1 and 2 indicate normal, near-limit and alarm conditions.
For hexadecimal status words the database keeps both the decoded number and
the original hexadecimal display string.

```sql
SELECT m.timestamp, d.name AS device, c.name AS channel, c.unit,
       m.value, m.quality, m.warning
FROM measurements AS m
JOIN channels AS c ON c.id = m.channel_id
JOIN devices AS d ON d.id = c.device_id
ORDER BY m.timestamp DESC
LIMIT 100;
```

### Existing CSV logs

Daily exports use local time and the original `log_YYYYMMDD.csv` naming.
Size limits, changed columns, incomplete files and pre-existing legacy logs
start a numbered file such as `log_YYYYMMDD_000001.csv`. Duplicate variable
names are qualified by device, for example `F70.temperature`.

Keep older CSVs in `LOG`. Historical Data merges those files with SQLite
and skips automatic exports already represented by the database. Legacy
files stay intact and are indexed in the separate `monitor_cache.sqlite`.
Live monitoring reads new batches by ID and falls back to CSV when no
primary database exists.

## Control the logger

Start or stop the logger from a terminal:

```text
SpecLogger start
SpecLogger stop
```

These commands control the installed **SpecLogger** scheduled task; they do not
start a separate logger process. Enable the startup task first if it is not yet
installed.

You can also use **Start** and **Stop** at the bottom of the configuration
editor. Current status is shown as **Running**, **Stopped**, or **Status
unavailable**. Operation results and errors appear in the **Messages** area.

## Start logging automatically without login

Open a terminal as Administrator and enable system startup:

```text
SpecLogger -startup True
```

The logger will start automatically after the next computer boot. A 30-second
delay allows USB and serial drivers to initialize first.

To run it immediately without rebooting:

```text
SpecLogger start
```

Disable automatic startup from an Administrator terminal:

```text
SpecLogger -startup False
```

The configuration editor also provides **Enable** and **Disable** startup
buttons. Administrator permission is normally required to use them. 

After **Enable**, open **Task Scheduler** and find **Speclogger** task, disable
**Stop the task if it runs longer than** in **settings**.


If the startup task was created by another administrator, a standard account
may show startup as **Unavailable**. If new log data is still being written, the
logger status displays **Running (log activity)**. Start and Stop remain disabled
until the editor is opened with sufficient permission.

## Use the monitor

Open the monitor normally:

```text
SpecMonitor
```

Use the monitoring-item controls to select which measurements are plotted. Use
**Historical Data** to open a separate historical-data window. Enter a start time
and duration, choose curves from the **Items to plot** checklist, then click
**OK** to plot the selected range in that window. This checklist is independent
of the main monitor's live-item selection. After data is loaded, checking or
unchecking an item updates the historical plot immediately without loading the
files again. The main monitor remains open and
continues displaying live data. Click **Reset** to cancel the current historical
request and clear the selection fields and plot.

The historical plot uses a time-only horizontal axis; its title shows the full
start and end date/time. Click **Save** to export the loaded Date, Time, and
currently checked measurement items to a CSV file. For a historical query
the export uses the original readings even when the plot is downsampled.

Click **Load** in the Historical Data window to open an existing SpecLog CSV
file in the historical plot. File loading is kept out of the main monitor so its
graph continues showing live data.

Click **Save Figure** to export the historical plot, including its title, axes,
curves, and legend, as a PNG image.

To load all available history, leave Start Time empty, keep Duration at **All**,
and click **OK**. The first import may take longer; later queries load only new or changed
files.

Start the monitor with a visible debug console when troubleshooting:

```text
SpecMonitor -debug True
```

Monitor curves use a high-contrast subset of the packaged Bruker color palette
that remains visible on a white background. They cycle through solid, dashed,
dotted, and dash-dot line shapes when additional curve styles are needed. Style
assignment is recalculated from the currently selected items, so selections that
fit within the color palette use solid lines only. These
application styles are stored internally in
`SpecLog/config/monitor_config.cfg`; they are separate from the public device
configuration.

Plot legends are displayed below the curves rather than over them. Legend and
axis text use larger fonts, and long legends automatically use additional
columns.

## Project layout

```text
SpecLog/
    SpecLogger.py    Public command for logger control and configuration
    SpecMonitor.py   Public command for launching the monitor
    config/          Configuration files, parsing, and editor behavior
    device/          Instrument lifecycle and transport protocols
    acquisition/     Fixed-rate scheduler, concurrent reads, and validation
    storage/         SQLite schema, batch writer, reader, and CSV export
    logger/          Logging coordinator, diagnostics, and Windows tasks
    monitor/         Live window, historical plots, axes, cache, and styles
    ui/              Qt widget layouts and Designer files
tests/               Tests grouped by feature
manual/              User manual and screenshots
```

The installed commands keep their existing names. The background processes
start in `logger/runner.py` and `monitor/runner.py`. New Python code can
import `SpecLog` from `SpecLog.logger`, `loggerConfig` from `SpecLog.config`,
and `MainWindow` from `SpecLog.monitor`. Run `python -m pytest -q` from
the repository root to check the project.

## Device architecture

Each instrument section in the configuration creates one `Device`. Instruments
can share a transport implementation while keeping separate connections and
retry schedules.

```text
SpecLog/device/
    __init__.py          Public imports and the legacy DEVICE alias
    manager.py           DeviceManager coordinates discovery and shutdown
    device.py            Device handles identification, queries and recovery
    protocols/
        __init__.py      Transport exports
        base.py          DeviceProtocol interface
        serial.py        SerialProtocol for serial and USB COM ports
```

Use `manager.devices[name]` to access an instrument. For example, with an
existing logger configuration and debug logger, you can query the configured
F70 and automatically close the connections on exit.

```python
from SpecLog.device import DeviceManager

with DeviceManager(config, debug_logger) as manager:
    compressor = manager.devices["F70"]
    if compressor.info.status:
        print(compressor.query("$TE140B8"))
```

To add a transport, implement `DeviceProtocol` in `protocols/` and pass a
mapping of protocol names to instances to `SpecLog(..., protocols=...)`.
A supplied mapping replaces the defaults, so include every protocol used
by the configuration.

## License

Copyright © 2026 Bruker. All rights reserved.

SpecLog is free software licensed under the
[GNU General Public License version 3](LICENSE).

## Common status messages

- **Running**: The logger is active and directly detectable.
- **Running (log activity)**: New data confirms that the logger is active, but
  the current Windows account cannot query the system startup task.
- **Stopped**: The logger is not running.
- **Status unavailable**: The current account cannot verify the logger state and
  no recent log activity was detected.
- **Startup Enabled**: Automatic logging is configured for system boot.
- **Startup Disabled**: The startup task exists but automatic boot startup is
  disabled.
- **Startup Unavailable**: Open the configuration editor as Administrator to
  inspect or control a task created by another administrator.
