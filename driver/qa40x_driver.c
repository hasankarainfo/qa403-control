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

#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <alsa/pcm_external.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/timerfd.h> // The "Alarm Clock"
#include <time.h>
#include <unistd.h>

#include "3rdparty/logc/log.h"
#include "usb_driver.h"

// --- DEBUG LOGGING ---
static pthread_mutex_t log_mutex    = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t buffer_mutex = PTHREAD_MUTEX_INITIALIZER;

static void log_lock_fn(bool lock, void *udata)
{
    pthread_mutex_t *m = (pthread_mutex_t *)udata;
    if (lock)
        pthread_mutex_lock(m);
    else
        pthread_mutex_unlock(m);
}

#define LOG_FILE_PATH "/tmp/qa40x_log.txt"
// Above this size at open the log starts empty; while running it never grows past LOG_MAX_BYTES.
#define LOG_START_EMPTY_BYTES (1024L * 1024L)
#define LOG_MAX_BYTES (2L * 1024L * 1024L)

// Writes one log line like the log library's own file writer, starting the file empty first when it is past
// LOG_MAX_BYTES (the file is open for appending, so writing goes on at its new end).
static void capped_file_callback(log_Event *event)
{
    FILE *fp = (FILE *)event->udata;
    if (ftell(fp) > LOG_MAX_BYTES) {
        fflush(fp);
        if (ftruncate(fileno(fp), 0) == 0)
            rewind(fp);
    }
    char stamp[64];
    stamp[strftime(stamp, sizeof(stamp), "%Y-%m-%d %H:%M:%S", event->time)] = '\0';
    fprintf(fp, "%s %-5s %s:%d: ", stamp, log_level_string(event->level), event->file, event->line);
    vfprintf(fp, event->fmt, event->ap);
    fprintf(fp, "\n");
    fflush(fp);
}

static void init_logging(void)
{
    log_set_lock(log_lock_fn, &log_mutex);
    log_set_quiet(true);
    log_set_level(LOG_INFO);

    FILE *fp = fopen(LOG_FILE_PATH, "ae");
    if (!fp)
        return;
    struct stat info;
    if (fstat(fileno(fp), &info) == 0 && info.st_size > LOG_START_EMPTY_BYTES && ftruncate(fileno(fp), 0) == 0)
        rewind(fp);
    log_add_callback(capped_file_callback, fp, LOG_INFO);
}

typedef struct {
    int32_t        *buffer;
    volatile size_t head;
    volatile size_t tail;
    size_t          size;
    size_t          frames_transferred;
} ring_buffer_t;

typedef struct {
    snd_pcm_ioplug_t io;
    int              running;
    unsigned int     rate;
    struct timespec  start_time;
    int              timer_fd; // <--- The "Heartbeat"
    ring_buffer_t    capture_buf;
    ring_buffer_t    playback_buf;

    usb_driver_t *usb_drv;

    unsigned long chunks_full;
    unsigned long chunks_partial;
    unsigned long chunks_empty;

    int    highpass_active;
    double highpass_previous_input[2];
    double highpass_previous_output[2];
} qa40x_priv_t;

// Corner frequency of the input high-pass, well below any measured band.
#define INPUT_HIGHPASS_HZ 2.0

// About five seconds of 2048-frame chunks at 48 kHz between playback reports in the log.
#define PLAYBACK_REPORT_CHUNKS 117

// --- RING BUFFER HELPERS ---
static void ring_buffer_write(ring_buffer_t *rb, const void *src, size_t frames)
{
    if (!rb || !rb->buffer)
        return;
    size_t         buffer_len_frames = rb->size / 2;
    size_t         write_ptr         = rb->head;
    size_t         frames_to_end     = buffer_len_frames - write_ptr;
    const uint8_t *src_bytes         = (const uint8_t *)src;

    if (frames <= frames_to_end) {
        memcpy(rb->buffer + (write_ptr * 2), src_bytes, frames * 8);
    } else {
        memcpy(rb->buffer + (write_ptr * 2), src_bytes, frames_to_end * 8);
        memcpy(rb->buffer, src_bytes + (frames_to_end * 8), (frames - frames_to_end) * 8);
    }
    rb->head = (write_ptr + frames) % buffer_len_frames;
}

static void ring_buffer_read(ring_buffer_t *rb, void *dst, size_t frames)
{
    if (!rb || !rb->buffer)
        return;
    size_t   buffer_len_frames = rb->size / 2;
    size_t   read_ptr          = rb->tail;
    size_t   frames_to_end     = buffer_len_frames - read_ptr;
    uint8_t *dst_bytes         = (uint8_t *)dst;

    if (frames <= frames_to_end) {
        memcpy(dst_bytes, rb->buffer + (read_ptr * 2), frames * 8);
    } else {
        memcpy(dst_bytes, rb->buffer + (read_ptr * 2), frames_to_end * 8);
        memcpy(dst_bytes + (frames_to_end * 8), rb->buffer, (frames - frames_to_end) * 8);
    }
    rb->tail = (read_ptr + frames) % buffer_len_frames;
}

static snd_pcm_sframes_t qa40x_pointer(snd_pcm_ioplug_t *io)
{
    qa40x_priv_t *priv = io->private_data;

    if (io->stream == SND_PCM_STREAM_PLAYBACK) {
        log_debug("qa40x_pointer playback %lu", (unsigned long)priv->playback_buf.frames_transferred);
        return priv->playback_buf.frames_transferred % io->buffer_size;
    } else {
        log_debug("qa40x_pointer capture %lu", (unsigned long)priv->capture_buf.frames_transferred);
        return priv->capture_buf.frames_transferred % io->buffer_size;
    }
}

// --- INPUT HIGH-PASS ---
// First-order high-pass (DC blocker) on the captured input, per channel:
// y[n] = x[n] - x[n-1] + r * y[n-1], r = exp(-2 pi fc / fs), fc = INPUT_HIGHPASS_HZ.
// It removes the input offset, whose leakage lifts the low end of a spectrum; the output
// is not filtered.
static void input_highpass(qa40x_priv_t *priv, int32_t *samples, int frames)
{
    unsigned int rate = priv->rate ? priv->rate : RATE_VAL_48K;
    double       r    = exp(-2.0 * M_PI * INPUT_HIGHPASS_HZ / (double)rate);
    if (!priv->highpass_active) {
        // Start from the current offset, so switching on gives no step.
        for (int channel = 0; channel < 2; channel++) {
            priv->highpass_previous_input[channel]  = frames > 0 ? samples[channel] : 0;
            priv->highpass_previous_output[channel] = 0.0;
        }
        priv->highpass_active = 1;
    }
    for (int frame = 0; frame < frames; frame++) {
        for (int channel = 0; channel < 2; channel++) {
            double input  = samples[frame * 2 + channel];
            double output = input - priv->highpass_previous_input[channel] +
                            r * priv->highpass_previous_output[channel];
            priv->highpass_previous_input[channel]  = input;
            priv->highpass_previous_output[channel] = output;
            if (output > 2147483647.0)
                output = 2147483647.0;
            else if (output < -2147483648.0)
                output = -2147483648.0;
            samples[frame * 2 + channel] = (int32_t)lrint(output);
        }
    }
}

// --- USB CALLBACK ---
static void on_qa40x_capture_data(void *user_data, uint8_t *data, int length)
{
    qa40x_priv_t *priv = (qa40x_priv_t *)user_data;

    if (length % 8 != 0) {
        return;
    }

    int      frames  = length / 8;
    int32_t *samples = (int32_t *)data;

    if (usb_driver_input_highpass())
        input_highpass(priv, samples, frames);
    else
        priv->highpass_active = 0;

    pthread_mutex_lock(&buffer_mutex);
    ring_buffer_write(&priv->capture_buf, samples, frames);
    priv->capture_buf.frames_transferred += frames;
    pthread_mutex_unlock(&buffer_mutex);

    log_debug("USB Capture Head: %lu", priv->capture_buf.head);
}

// --- USB TX CALLBACK ---
static int on_qa40x_playback_data(void *user_data, uint8_t *data, int length)
{
    log_debug("USB Playback Head: %d", length);

    qa40x_priv_t *priv          = (qa40x_priv_t *)user_data;
    int           frames_needed = length / 8;

    pthread_mutex_lock(&buffer_mutex);

    size_t buffer_len_frames = priv->playback_buf.size / 2;
    size_t read_ptr          = priv->playback_buf.tail;
    size_t write_ptr         = priv->playback_buf.head;

    // Calculate available data
    size_t available = (write_ptr >= read_ptr) ? (write_ptr - read_ptr) : (buffer_len_frames - read_ptr + write_ptr);

    // Send what the application has written; pad the rest of the chunk with silence so the
    // hardware clock keeps running. A sound server keeps its buffer low on purpose, so waiting
    // for a whole chunk would send nothing but silence.
    size_t frames_sent = available < (size_t)frames_needed ? available : (size_t)frames_needed;
    if (frames_sent > 0)
        ring_buffer_read(&priv->playback_buf, data, frames_sent);
    if (frames_sent < (size_t)frames_needed)
        memset(data + frames_sent * 8, 0, (frames_needed - frames_sent) * 8);

    if (frames_sent == (size_t)frames_needed)
        priv->chunks_full++;
    else if (frames_sent > 0)
        priv->chunks_partial++;
    else
        priv->chunks_empty++;
    // The report is written only for a window with a gap inside playback: a partial chunk, or both full and
    // silent chunks. A window of only full or only silent chunks writes nothing.
    if (priv->chunks_full + priv->chunks_partial + priv->chunks_empty >= PLAYBACK_REPORT_CHUNKS) {
        if (priv->chunks_partial > 0 || (priv->chunks_full > 0 && priv->chunks_empty > 0))
            log_info("Playback chunks: full %lu, partial %lu, silent %lu", priv->chunks_full, priv->chunks_partial,
                     priv->chunks_empty);
        priv->chunks_full = priv->chunks_partial = priv->chunks_empty = 0;
    }

    priv->playback_buf.frames_transferred += frames_needed;
    pthread_mutex_unlock(&buffer_mutex);

    return length;
}

// --- TRANSFER: Generator ---
static snd_pcm_sframes_t qa40x_transfer(snd_pcm_ioplug_t *io, const snd_pcm_channel_area_t *areas,
                                        snd_pcm_uframes_t offset, snd_pcm_uframes_t size)
{
    log_debug("Transfer: size=%lu, offset=%lu", (unsigned long)size, (unsigned long)offset);
    qa40x_priv_t *priv       = (qa40x_priv_t *)io;
    int32_t      *pcm_buffer = (int32_t *)((char *)areas->addr + (areas->first + areas->step * offset) / 8);

    pthread_mutex_lock(&buffer_mutex);
    if (io->stream == SND_PCM_STREAM_CAPTURE) {
        log_debug("Transfer: SND_PCM_STREAM_CAPTURE");
        ring_buffer_read(&priv->capture_buf, pcm_buffer, size);
    } else {
        log_debug("Transfer: SND_PCM_STREAM_PLAYBACK");
        ring_buffer_write(&priv->playback_buf, pcm_buffer, size);
    }
    pthread_mutex_unlock(&buffer_mutex);

    return size;
}

static int qa40x_poll_descriptors(snd_pcm_ioplug_t *io, struct pollfd *pfd, unsigned int space)
{
    qa40x_priv_t *priv = io->private_data;
    if (space < 1)
        return -EINVAL;

    pfd[0].fd     = priv->timer_fd;
    pfd[0].events = POLLIN | POLLOUT; // important for playback clients
    return 1;
}

static int qa40x_poll_revents(snd_pcm_ioplug_t *io, struct pollfd *pfd, unsigned int nfds, unsigned short *revents)
{
    (void)nfds;
    qa40x_priv_t *priv = io->private_data;

    *revents = 0;

    if (pfd[0].revents & POLLIN) {
        uint64_t expirations;
        while (read(priv->timer_fd, &expirations, sizeof(expirations)) > 0) {
            /* drain */
        }

        *revents = (io->stream == SND_PCM_STREAM_PLAYBACK) ? POLLOUT : POLLIN;
    }

    if (pfd[0].revents & (POLLERR | POLLNVAL))
        *revents |= pfd[0].revents;

    return 0;
}

static int qa40x_hw_constraint(qa40x_priv_t *priv)
{
    snd_pcm_ioplug_t *io = &priv->io;

    // RW Only (No MMAP)
    static const unsigned int access_list[] = {SND_PCM_ACCESS_RW_INTERLEAVED};

    static const unsigned int format_list[] = {SND_PCM_FORMAT_S32_LE};
    static const unsigned int rate_list[]   = {RATE_VAL_48K, RATE_VAL_96K, RATE_VAL_192K};

    snd_pcm_ioplug_set_param_list(io, SND_PCM_IOPLUG_HW_ACCESS, 1, access_list);
    snd_pcm_ioplug_set_param_list(io, SND_PCM_IOPLUG_HW_FORMAT, 1, format_list);
    snd_pcm_ioplug_set_param_minmax(io, SND_PCM_IOPLUG_HW_CHANNELS, 2, 2);
    snd_pcm_ioplug_set_param_list(io, SND_PCM_IOPLUG_HW_RATE, 3, rate_list);

    // Constraints are in BYTES. S32_LE Stereo = 8 bytes per frame.
    snd_pcm_ioplug_set_param_minmax(io, SND_PCM_IOPLUG_HW_PERIOD_BYTES, 1024 * 8, 16384 * 8);
    snd_pcm_ioplug_set_param_minmax(io, SND_PCM_IOPLUG_HW_BUFFER_BYTES, 4096 * 8, 65536 * 8);
    snd_pcm_ioplug_set_param_minmax(io, SND_PCM_IOPLUG_HW_PERIODS, 2, 64);

    return 0;
}

static int qa40x_hw_params(snd_pcm_ioplug_t *io, snd_pcm_hw_params_t *params)
{
    qa40x_priv_t *priv = (qa40x_priv_t *)io;
    priv->rate         = io->rate;
    log_info("qa40x_hw_params: rate set to %u", priv->rate);
    return 0;
}

static int qa40x_prepare(snd_pcm_ioplug_t *io)
{
    qa40x_priv_t *priv = (qa40x_priv_t *)io;

    // --- BUFFER SETUP (Must be before threads) ---
    if (io->stream == SND_PCM_STREAM_PLAYBACK) {
        priv->playback_buf.size = io->buffer_size * 2;
        log_debug("Playback Buffer Size: %lu (Frames: %lu)", priv->playback_buf.size, io->buffer_size);

        if (priv->playback_buf.buffer)
            free(priv->playback_buf.buffer);
        priv->playback_buf.buffer             = calloc(priv->playback_buf.size, sizeof(int32_t));
        priv->playback_buf.head               = 0;
        priv->playback_buf.tail               = 0;
        priv->playback_buf.frames_transferred = 0;
    } else {
        priv->capture_buf.size = io->buffer_size * 2;
        log_debug("Capture Buffer Size: %lu (Frames: %lu)", priv->capture_buf.size, io->buffer_size);

        if (priv->capture_buf.buffer)
            free(priv->capture_buf.buffer);
        priv->capture_buf.buffer             = calloc(priv->capture_buf.size, sizeof(int32_t));
        priv->capture_buf.head               = 0;
        priv->capture_buf.tail               = 0;
        priv->capture_buf.frames_transferred = 0;
    }

    if (!priv->usb_drv) {
        if (io->stream == SND_PCM_STREAM_PLAYBACK) {
            priv->usb_drv = usb_driver_init(NULL, on_qa40x_playback_data, priv);
        } else {
            priv->usb_drv = usb_driver_init(on_qa40x_capture_data, NULL, priv);
        }
    }

    if (!priv->usb_drv) {
        log_error("usb_driver_init FAILED (returned NULL)");
        return -ENODEV; // or -EIO, but ENODEV is more informative
    }

    return 0;
}

static int qa40x_start(snd_pcm_ioplug_t *io)
{
    qa40x_priv_t *priv = (qa40x_priv_t *)io;

    log_debug("qa40x_start(): stream=%s", (io->stream == SND_PCM_STREAM_PLAYBACK) ? "PLAYBACK" : "CAPTURE");

    int rc = usb_driver_start(priv->usb_drv, priv->rate);
    if (rc < 0) {
        log_error("usb_driver_start FAILED rc=%d", rc);
        return rc; // IMPORTANT: propagate the real negative errno-style code if
                   // your driver returns one
    }

    priv->running = 1;
    log_debug("DEBUG: Driver Started (USB Mode)");

    // heartbeat
    struct itimerspec ts   = {0};
    ts.it_interval.tv_nsec = 1000000;
    ts.it_value.tv_nsec    = 1000000;
    if (timerfd_settime(priv->timer_fd, 0, &ts, NULL) < 0) {
        log_error("timerfd_settime FAILED errno=%d (%s)", errno, strerror(errno));
        return -errno;
    }

    return 0;
}

static int qa40x_stop(snd_pcm_ioplug_t *io)
{
    log_info("Driver Stopped");

    qa40x_priv_t *priv = (qa40x_priv_t *)io;
    priv->running      = 0;

    // Stop Timer
    struct itimerspec ts = {0};
    timerfd_settime(priv->timer_fd, 0, &ts, NULL);
    return 0;
}

static int qa40x_close(snd_pcm_ioplug_t *io)
{
    log_info("Driver Closed");

    qa40x_priv_t *priv = (qa40x_priv_t *)io;
    qa40x_stop(io);

    usb_driver_free(priv->usb_drv, priv);
    priv->usb_drv = NULL;

    if (priv->capture_buf.buffer) {
        free(priv->capture_buf.buffer);
        priv->capture_buf.buffer = NULL;
    }
    if (priv->playback_buf.buffer) {
        free(priv->playback_buf.buffer);
        priv->playback_buf.buffer = NULL;
    }

    close(priv->timer_fd);
    free(priv);

    return 0;
}

static const snd_pcm_ioplug_callback_t qa40x_ops = {
    .hw_params        = qa40x_hw_params,
    .prepare          = qa40x_prepare,
    .start            = qa40x_start,
    .stop             = qa40x_stop,
    .pointer          = qa40x_pointer,
    .transfer         = qa40x_transfer,
    .poll_descriptors = qa40x_poll_descriptors,
    .poll_revents     = qa40x_poll_revents,
    .close            = qa40x_close,
};

int snd_pcm_qa40x_open(snd_pcm_t **pcmp, const char *name, snd_config_t *root, snd_config_t *conf,
                       snd_pcm_stream_t stream, int mode)
{
    log_info("qa40x_open: name=%s", name);

    return 0;
}

SND_PCM_PLUGIN_DEFINE_FUNC(qa40x)
{
    qa40x_priv_t *priv = calloc(1, sizeof(qa40x_priv_t));

    static pthread_once_t log_once = PTHREAD_ONCE_INIT;
    pthread_once(&log_once, init_logging);

    if (!priv)
        return -ENOMEM;

    // Optional setting: control_file "<path>" names the range control file.
    snd_config_iterator_t it, next;
    snd_config_for_each(it, next, conf)
    {
        snd_config_t *node = snd_config_iterator_entry(it);
        const char   *id;
        const char   *text;
        if (snd_config_get_id(node, &id) < 0)
            continue;
        if (strcmp(id, "control_file") == 0 && snd_config_get_string(node, &text) == 0)
            usb_driver_set_control_file(text);
    }
    const char *env_path = getenv("QA40X_CONTROL_FILE");
    if (env_path)
        usb_driver_set_control_file(env_path);

    // Create Non-Blocking Timer
    priv->timer_fd = timerfd_create(CLOCK_MONOTONIC, TFD_NONBLOCK);
    if (priv->timer_fd < 0) {
        free(priv);
        return -1;
    }

    priv->io.version      = SND_PCM_IOPLUG_VERSION;
    priv->io.name         = "QA40x Driver";
    priv->io.callback     = &qa40x_ops;
    priv->io.private_data = priv;
    priv->io.mmap_rw      = 0; // Disable MMAP explicitly

    if (snd_pcm_ioplug_create(&priv->io, name, stream, mode) < 0) {
        qa40x_close(&priv->io);
        return -1;
    }
    priv->rate = RATE_VAL_48K;
    qa40x_hw_constraint(priv);
    *pcmp = priv->io.pcm;
    return 0;
}
SND_PCM_PLUGIN_SYMBOL(qa40x);
