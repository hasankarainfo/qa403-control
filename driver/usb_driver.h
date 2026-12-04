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

#ifndef USB_DRIVER_H
#define USB_DRIVER_H

#include <stdint.h>

#define USB_CHUNK_SIZE 16384

#define RATE_VAL_48K 48000
#define RATE_VAL_96K 96000
#define RATE_VAL_192K 192000

typedef struct usb_driver_s usb_driver_t;
typedef void (*usb_capture_callback_t)(void *user_data, uint8_t *data, int length);
typedef int (*usb_playback_callback_t)(void *user_data, uint8_t *data, int length);

usb_driver_t *usb_driver_init(usb_capture_callback_t capture_callback, usb_playback_callback_t playback_callback,
                              void *user_data);
int           usb_driver_start(usb_driver_t *drv, unsigned int rate);
void          usb_driver_stop(usb_driver_t *drv);
void          usb_driver_free(usb_driver_t *drv, void *user_data);
void          usb_driver_set_control_file(const char *path);
int           usb_driver_input_highpass(void);

#endif
