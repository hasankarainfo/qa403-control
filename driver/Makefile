CC = gcc
CFLAGS = -shared -fPIC -DPIC -Wall -O2
LIBS = -lasound -lpthread -lusb-1.0 -lm

TARGET = libasound_module_pcm_qa40x.so
SRCS = qa40x_driver.c usb_driver.c 3rdparty/logc/log.c

# Default installation path for 64-bit Debian/Ubuntu
INSTALL_DIR = /usr/lib/x86_64-linux-gnu/alsa-lib

all: $(TARGET)

# Built beside the target and renamed onto it: a running sound server keeps the old file
# mapped, and overwriting a mapped library in place crashes that server.
$(TARGET): $(SRCS) usb_driver.h
	$(CC) $(CFLAGS) $(SRCS) -o $(TARGET).new $(LIBS)
	mv -f $(TARGET).new $(TARGET)

clean:
	rm -f $(TARGET)

install: $(TARGET)
	sudo install -m 644 $(TARGET) $(INSTALL_DIR)/$(TARGET)

log:
	tail -f /tmp/qa40x_log.txt

fmt:
	clang-format -i qa40x_driver.c usb_driver.c usb_driver.h

.PHONY: all clean install log format