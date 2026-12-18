/*
 * QA40x ALSA ioplug plugin – QA40x as a sound card
 * Copyright (C) 2025 WACKYprog
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#include "usb_driver.h"
#include "3rdparty/logc/log.h"
#include <libusb-1.0/libusb.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define VENDOR_ID 0x16C0
#define PRODUCT_ID 0x4E39
#define REG_INPUT_GAIN 5
#define REG_OUTPUT_GAIN 6
#define REG_START_STOP 8
#define REG_SAMPLE_RATE 9

#define RATE_REG_VAL_48K 0
#define RATE_REG_VAL_96K 1
#define RATE_REG_VAL_192K 2

/*
 * Gain Mappings for QA40x Hardware:
 *
 * Input Gain (Full Scale Range):
 * 0 = +42 dBV | 1 = +32 dBV | 2 = +22 dBV
 * 3 = +12 dBV | 4 = +2 dBV  | 5 = -8 dBV
 *
 * Output Gain (Full Scale Range):
 * 0 = -12 dBV | 1 = -2 dBV
 * 2 = +8 dBV  | 3 = +18 dBV
 */
#define DEFAULT_INPUT_GAIN 0
#define DEFAULT_OUTPUT_GAIN 0

#define CONTROL_CHECK_MS 250
#define INPUT_RANGE_MAX 5
#define OUTPUT_RANGE_MAX 3

/* Range control file: plain text lines "input_range=N" and "output_range=N".
 * A control window writes it; the playback thread re-reads it when its time stamp changes
 * and switches the relays while streaming. */
static char            g_control_path[512] = "";
static int             g_input_range       = DEFAULT_INPUT_GAIN;
static int             g_output_range      = DEFAULT_OUTPUT_GAIN;
static volatile int    g_input_highpass    = 0;
static struct timespec g_control_stamp     = {0, 0};

static usb_driver_t   *g_drv             = NULL;
static int             g_ref_count       = 0;
static pthread_mutex_t g_singleton_mutex = PTHREAD_MUTEX_INITIALIZER;

struct usb_driver_s {
    libusb_context         *ctx;
    libusb_device_handle   *dev_handle;
    int                     running;
    pthread_t               playback_thread;
    pthread_t               capture_thread;
    usb_capture_callback_t  capture_callback;
    void                   *capture_user_data;
    usb_playback_callback_t playback_callback;
    void                   *playback_user_data;
    pthread_mutex_t         callback_mutex;
    unsigned int            rate;
};

static void set_reg(libusb_device_handle *dev, uint8_t reg, uint32_t value)
{
    unsigned char packet[5];
    packet[0] = reg;
    packet[1] = (value >> 24) & 0xFF;
    packet[2] = (value >> 16) & 0xFF;
    packet[3] = (value >> 8) & 0xFF;
    packet[4] = value & 0xFF;
    int actual;
    libusb_bulk_transfer(dev, 0x01, packet, 5, &actual, 1000);
}

void usb_driver_set_control_file(const char *path)
{
    if (path && *path)
        snprintf(g_control_path, sizeof(g_control_path), "%s", path);
}

static void read_control_file(int *input_range, int *output_range)
{
    FILE *fp = fopen(g_control_path, "re");
    if (!fp)
        return;
    char line[128];
    int  value;
    while (fgets(line, sizeof(line), fp)) {
        if (sscanf(line, "input_range=%d", &value) == 1 && value >= 0 && value <= INPUT_RANGE_MAX)
            *input_range = value;
        else if (sscanf(line, "output_range=%d", &value) == 1 && value >= 0 && value <= OUTPUT_RANGE_MAX)
            *output_range = value;
        else if (sscanf(line, "input_highpass=%d", &value) == 1) {
            if ((value != 0) != g_input_highpass)
                log_info("USB: input high-pass %s", value ? "on" : "off");
            g_input_highpass = value != 0;
        }
    }
    fclose(fp);
}

int usb_driver_input_highpass(void)
{
    return g_input_highpass;
}

/* Applies the ranges from the control file; force sets the relays even when nothing changed. */
static void apply_control(libusb_device_handle *dev, int force)
{
    int input_range  = g_input_range;
    int output_range = g_output_range;
    if (g_control_path[0]) {
        struct stat info;
        if (stat(g_control_path, &info) == 0) {
            int changed = info.st_mtim.tv_sec != g_control_stamp.tv_sec ||
                          info.st_mtim.tv_nsec != g_control_stamp.tv_nsec;
            if (changed) {
                g_control_stamp = info.st_mtim;
                read_control_file(&input_range, &output_range);
            }
        }
    }
    if (force || input_range != g_input_range) {
        set_reg(dev, REG_INPUT_GAIN, (uint32_t)input_range);
        log_info("USB: input range %d", input_range);
    }
    if (force || output_range != g_output_range) {
        set_reg(dev, REG_OUTPUT_GAIN, (uint32_t)output_range);
        log_info("USB: output range %d", output_range);
    }
    g_input_range  = input_range;
    g_output_range = output_range;
}

static long elapsed_ms(const struct timespec *since)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (now.tv_sec - since->tv_sec) * 1000L + (now.tv_nsec - since->tv_nsec) / 1000000L;
}

static void *playback_worker(void *arg)
{
    usb_driver_t   *drv          = (usb_driver_t *)arg;
    unsigned char  *playback_buf = malloc(USB_CHUNK_SIZE);
    int             actual;
    struct timespec last_check;
    clock_gettime(CLOCK_MONOTONIC, &last_check);
    log_info("USB: Playback thread started");
    while (drv->running) {
        if (elapsed_ms(&last_check) >= CONTROL_CHECK_MS) {
            apply_control(drv->dev_handle, 0);
            clock_gettime(CLOCK_MONOTONIC, &last_check);
        }
        pthread_mutex_lock(&drv->callback_mutex);
        int have_callback = drv->playback_callback != NULL;
        if (have_callback) {
            int filled = drv->playback_callback(drv->playback_user_data, playback_buf, USB_CHUNK_SIZE);
            if (filled < USB_CHUNK_SIZE) {
                memset(playback_buf + filled, 0, USB_CHUNK_SIZE - filled);
            }
        }
        pthread_mutex_unlock(&drv->callback_mutex);
        if (have_callback) {

            // Flip Left and Right channels (S32_LE format)
            int32_t *samples = (int32_t *)playback_buf;
            for (size_t i = 0; i < USB_CHUNK_SIZE / sizeof(int32_t); i += 2) {
                int32_t tmp    = samples[i];
                samples[i]     = samples[i + 1];
                samples[i + 1] = tmp;
            }
        } else {
            memset(playback_buf, 0, USB_CHUNK_SIZE);
        }
        int r = libusb_bulk_transfer(drv->dev_handle, 0x02, playback_buf, USB_CHUNK_SIZE, &actual, 1000);
        if (r == LIBUSB_ERROR_NO_DEVICE) {
            log_error("USB Playback: the device is gone, the playback thread stops");
            break;
        }
        if (r != 0 && r != LIBUSB_ERROR_TIMEOUT) {
            log_error("USB Playback Error: %s", libusb_error_name(r));
        }
    }
    free(playback_buf);
    return NULL;
}

static void *capture_worker(void *arg)
{
    usb_driver_t  *drv         = (usb_driver_t *)arg;
    unsigned char *capture_buf = malloc(USB_CHUNK_SIZE);
    int            actual_length;

    log_info("USB: Capture thread started");
    while (drv->running) {
        int r = libusb_bulk_transfer(drv->dev_handle, 0x82, capture_buf, USB_CHUNK_SIZE, &actual_length, 1000);
        if (r == 0 && actual_length > 0) {
            pthread_mutex_lock(&drv->callback_mutex);
            if (drv->capture_callback)
                drv->capture_callback(drv->capture_user_data, capture_buf, actual_length);
            pthread_mutex_unlock(&drv->callback_mutex);
        } else if (r == LIBUSB_ERROR_NO_DEVICE) {
            log_error("USB Capture: the device is gone, the capture thread stops");
            break;
        } else if (r != 0 && r != LIBUSB_ERROR_TIMEOUT) {
            log_error("USB Capture Error: %s", libusb_error_name(r));
        }
    }
    free(capture_buf);
    return NULL;
}

usb_driver_t *usb_driver_init(usb_capture_callback_t capture_callback, usb_playback_callback_t playback_callback,
                              void *user_data)
{
    pthread_mutex_lock(&g_singleton_mutex);
    if (!g_drv) {
        g_drv = calloc(1, sizeof(usb_driver_t));
        if (g_drv)
            pthread_mutex_init(&g_drv->callback_mutex, NULL);
        if (g_drv) {
            if (libusb_init(&g_drv->ctx) < 0) {
                free(g_drv);
                g_drv = NULL;
            } else {
                g_drv->dev_handle = libusb_open_device_with_vid_pid(g_drv->ctx, VENDOR_ID, PRODUCT_ID);
                if (!g_drv->dev_handle) {
                    libusb_exit(g_drv->ctx);
                    free(g_drv);
                    g_drv = NULL;
                } else {
                    if (libusb_kernel_driver_active(g_drv->dev_handle, 0) == 1)
                        libusb_detach_kernel_driver(g_drv->dev_handle, 0);
                    if (libusb_claim_interface(g_drv->dev_handle, 0) < 0) {
                        libusb_close(g_drv->dev_handle);
                        libusb_exit(g_drv->ctx);
                        free(g_drv);
                        g_drv = NULL;
                    }
                }
            }
        }
    }

    if (g_drv) {
        pthread_mutex_lock(&g_drv->callback_mutex);
        if (capture_callback) {
            g_drv->capture_callback  = capture_callback;
            g_drv->capture_user_data = user_data;
        }
        if (playback_callback) {
            g_drv->playback_callback  = playback_callback;
            g_drv->playback_user_data = user_data;
        }
        pthread_mutex_unlock(&g_drv->callback_mutex);
        g_ref_count++;
    }

    usb_driver_t *ret = g_drv;
    pthread_mutex_unlock(&g_singleton_mutex);
    return ret;
}

int usb_driver_start(usb_driver_t *drv, unsigned int rate)
{
    if (!drv)
        return -1;

    pthread_mutex_lock(&g_singleton_mutex);
    // Input and output share one hardware clock. A start at the running rate joins the
    // running hardware; a start at another rate restarts it at the new rate (a sound server
    // moves both of its streams to the new rate together).
    if (drv->running || drv->playback_thread != 0 || drv->capture_thread != 0) {
        if (rate == drv->rate) {
            pthread_mutex_unlock(&g_singleton_mutex);
            return 0;
        }
        log_info("USB: rate change %u -> %u Hz, restarting hardware", drv->rate, rate);
        drv->running = 0;
        if (drv->playback_thread)
            pthread_join(drv->playback_thread, NULL);
        if (drv->capture_thread)
            pthread_join(drv->capture_thread, NULL);
        drv->playback_thread = 0;
        drv->capture_thread  = 0;
    }
    drv->rate = rate;

    uint32_t RATE_REG_VAL = RATE_REG_VAL_48K;
    if (rate == RATE_VAL_96K)
        RATE_REG_VAL = RATE_REG_VAL_96K;
    else if (rate == RATE_VAL_192K)
        RATE_REG_VAL = RATE_REG_VAL_192K;

    log_info("USB: Starting hardware at %u Hz (reg value %u)", rate, RATE_REG_VAL);
    set_reg(drv->dev_handle, REG_START_STOP, 0);
    usleep(100000);
    set_reg(drv->dev_handle, REG_SAMPLE_RATE, RATE_REG_VAL);
    g_control_stamp.tv_sec  = 0;
    g_control_stamp.tv_nsec = 0;
    apply_control(drv->dev_handle, 1);
    set_reg(drv->dev_handle, REG_START_STOP, 5);

    drv->running = 1;
    if (pthread_create(&drv->playback_thread, NULL, playback_worker, drv) != 0) {
        log_error("USB: Failed to create playback thread");
        goto error_cleanup;
    }

    usleep(1000);
    if (pthread_create(&drv->capture_thread, NULL, capture_worker, drv) != 0) {
        log_error("USB: Failed to create capture thread");
        goto error_cleanup;
    }

    pthread_mutex_unlock(&g_singleton_mutex);
    return 0;

error_cleanup:
    drv->running = 0;
    set_reg(drv->dev_handle, REG_START_STOP, 0);
    if (drv->playback_thread)
        pthread_join(drv->playback_thread, NULL);
    drv->playback_thread = 0;
    pthread_mutex_unlock(&g_singleton_mutex);
    return -1;
}

void usb_driver_stop(usb_driver_t *drv)
{
    if (!drv)
        return;

    pthread_mutex_lock(&g_singleton_mutex);
    if (drv->running) {
        drv->running = 0;
        log_info("USB: Stopping threads and hardware...");

        if (drv->playback_thread)
            pthread_join(drv->playback_thread, NULL);
        if (drv->capture_thread)
            pthread_join(drv->capture_thread, NULL);
        drv->playback_thread = 0;
        drv->capture_thread  = 0;

        set_reg(drv->dev_handle, REG_START_STOP, 0);
    }
    pthread_mutex_unlock(&g_singleton_mutex);
}

void usb_driver_free(usb_driver_t *drv, void *user_data)
{
    if (!drv)
        return;
    pthread_mutex_lock(&g_singleton_mutex);
    if (drv == g_drv) {
        // The closing stream's state is freed after this call: drop its callback first, under
        // the lock the worker threads hold while they call it.
        pthread_mutex_lock(&drv->callback_mutex);
        if (drv->capture_user_data == user_data) {
            drv->capture_callback  = NULL;
            drv->capture_user_data = NULL;
        }
        if (drv->playback_user_data == user_data) {
            drv->playback_callback  = NULL;
            drv->playback_user_data = NULL;
        }
        pthread_mutex_unlock(&drv->callback_mutex);
        g_ref_count--;
        if (g_ref_count <= 0) {
            pthread_mutex_unlock(&g_singleton_mutex);
            usb_driver_stop(drv);
            pthread_mutex_lock(&g_singleton_mutex);

            if (g_drv->dev_handle) {
                libusb_close(g_drv->dev_handle);
            }
            if (g_drv->ctx) {
                libusb_exit(g_drv->ctx);
            }
            free(g_drv);
            g_drv       = NULL;
            g_ref_count = 0;
        }
    }
    pthread_mutex_unlock(&g_singleton_mutex);
}