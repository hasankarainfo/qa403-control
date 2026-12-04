# QA40x ALSA ioplug Plugin (QA40x as a Sound Card)

This project provides a native ALSA (Advanced Linux Sound Architecture) driver for the **QA40x Audio Analyzer**. It is implemented as an `ioplug` plugin, allowing standard Linux audio applications (like `aplay`, `arecord`, `REW`, `Audacity`, or any other audio app) to communicate directly with the QA40x hardware via USB as with any other sound card.

## Features

- **Full Duplex**: Supports simultaneous playback and capture.
- **High Resolution**: Supports 32-bit (S32_LE) samples.
- **Multiple Sample Rates**: Supports 48kHz, 96kHz, and 192kHz.
- **Thread Safe**: Uses a singleton driver model with mutex protection for robust multi-stream access.

![REW measurement screenshot](https://github.com/WACKYprog/QA40x-ALSA-plug/blob/main/screenshot/REW5.png?raw=true)

## Limitation

1. For an analyzer, the ability to play and capture simultaneously is extremely important. While the plugin is implemented to support full-duplex operation, success is highly dependent on how the application initializes the ALSA device. It has been successfully tested with the most recent version of REW (Room EQ Wizard). However, running separate  `aplay` and `arecord` at the same time will definitely result in an error as they are separate processes and cannot share the raw USB handle. Long-term, I plan to resolve this issue by abstracting USB handling to a separate daemon (similar to the `bluez-alsa` plugin).

2. There is currently no clear way to expose gain or attenuation settings to 3rd party applications via ALSA controls. In the current version, the only way to change these is to modify the following values in `usb_driver.c` and recompile:
   ```c
   #define DEFAULT_INPUT_GAIN  0
   #define DEFAULT_OUTPUT_GAIN 0
   ```

3. To use the plugin in REW, ensure you select a supported sampling rate (48kHz, 96kHz, or 192kHz).


4. Tested only on QA403. Buy may or may not work with other models.

## Prerequisites

You will need the development headers for ALSA and libusb-1.0. On Debian/Ubuntu-based systems, install them using:

```bash
sudo apt-get update
sudo apt-get install libasound2-dev libusb-1.0-0-dev gcc make
```

## Building

To compile the shared library:
```bash
make
```

## Installation

### 1. Install the Library
ALSA looks for plugins in a specific directory. You need to copy the `.so` file to your system's ALSA path.


**For 64-bit Debian/Ubuntu:**
```bash
sudo make install
```

or 

```
sudo install -m 644 libasound_module_pcm_qa40x.so   /usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_pcm_qa40x.so
```


### 2. Define the ALSA Device
Add the following to your local ALSA configuration file (`~/.asoundrc`) for user or system-wide file (`/etc/asound.conf`):

```text
pcm.qa40x {
    type qa40x
}

pcm.qa40x_plug {
    type plug
    slave.pcm "qa40x"
}
```

Optionly can use absolute path to ensure ALSA finds the plugin or for developemnt use

```text
pcm_type.qa40x {
    lib "/path/to/libasound_module_pcm_qa40x.so"
}

pcm.qa40x {
    type qa40x
}

pcm.qa40x_plug {
    type plug
    slave.pcm "qa40x"
}

```

### 3. Configure Permissions (udev)
By default, Linux restricts raw USB access. Create a udev rule to allow your user to access the QA40x without `sudo`:

1. Create the file:
   ```bash
   sudo nano /etc/udev/rules.d/99-qa40x.rules
   ```
2. Add this line:
   ```text
   SUBSYSTEM=="usb", ATTR{idVendor}=="16c0", ATTR{idProduct}=="4e39", MODE="0666", GROUP="audio"
   ```
3. Reload rules and replug the device:
   ```bash
   sudo udevadm control --reload-rules && sudo udevadm trigger
   ```

## Usage

You can now use the device with any ALSA-compatible software using the name `qa40x_plug`.

**Playback Test:**
```bash
aplay -D qa40x_plug -f S32_LE -r 48000 -c 2 your_audio_file.wav
```

**Capture Test:**
```bash
arecord -D qa40x_plug -f S32_LE -r 96000 -c 2 -d 5 test_capture.wav
```

**Left/Right Channel Test:**
speaker-test -D qa40x -r 48000 -F S32_LE -c 2 -t sin





## Debugging

The driver uses a logging library that outputs to both `stderr` and a log file.

 - **Log File**: `/tmp/qa40x_log.txt` (You can view it with `make log`)
- **Environment Variable**: You can disable logging by setting `QA40X_LOG=0`.

Example with debug output:
```bash
QA40X_LOG=1 aplay -D qa40x_plug ...
```

## License

This project is licensed under the GPL-3.0 License - see the LICENSE file for details.
Includes `log.c` by rxi (MIT).

---
*Note: This driver is an independent implementation and is not affiliated with QuantAsylum. The author assumes no responsibility or liability for any damage caused to the QA40x hardware or connected devices. Use at your own risk.*
