# Source of this driver

- Project: QA40x ALSA ioplug plugin, https://github.com/WACKYprog/QA40x-ALSA-plug
- Taken at commit 511ebe4626529e947f550f617ba0ced22eb00f66 (27 December 2025), licence GPL-3.0 (see `license`).
- Kept here as plain files, without its own git folder, so the project's backup stores the content.

## Local changes

- `usb_driver.c`: the input and output ranges come from a control file (`input_range=N`,
  `output_range=N`) named by the sound device's `control_file` setting or the
  `QA40X_CONTROL_FILE` environment variable; the playback thread re-reads it every 250 ms and
  switches the relays while streaming.
- `qa40x_driver.c`: reads the `control_file` setting; the log file is used only when it opens.
- The built library is kept in the folder so the package works without a compiler.
