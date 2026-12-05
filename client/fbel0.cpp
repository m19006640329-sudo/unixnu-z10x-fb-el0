// fbel0 — minimal EL0 IOKit client for the UniXNU z10x iPadOS 17.7.11 framebuffer bring-up.
//
// Runs as a root launchd daemon from /private/var/ngpu/bin/fbel0 (staged into the Data seed and
// exposed through the kernel's gpu-addon=1 union mount over /System/Library/LaunchDaemons).
// It performs the one thing the kernel-side probes could not prove: a *real userspace* open of the
// published IOMobileFramebuffer service followed by IOConnectMapMemory64(type 0), then writes a
// magenta rectangle through the returned user VA and keeps refreshing it so the screendump can see it.
//
// Evidence channels:
//   - /dev/console (shows up in the QEMU UART log)          -> FBEL0: ... lines
//   - framebuffer pixels at (400,200)-(600,400)             -> magenta 0xFFFF00FF (XRGB8888)
//   - kernel counters native_framebuffer_open_*/mem_calls   -> read with gdb

#include <IOKit/IOKitLib.h>
#include <CoreFoundation/CoreFoundation.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>

#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

namespace {

constexpr unsigned kFbWidth = 800;
constexpr unsigned kFbHeight = 600;
constexpr unsigned kFbRowBytes = 3200;      // 800 * 4, the ramfb stride reported by DarwinBoot
constexpr unsigned kRectX = 400;
constexpr unsigned kRectY = 200;
constexpr unsigned kRectW = 200;
constexpr unsigned kRectH = 200;
constexpr unsigned kRectPixel = 0xFFFF00FFu;  // XRGB8888 magenta
constexpr unsigned kRefreshSeconds = 2;

int g_console = -1;

void fb_log(const char *fmt, ...)
{
	char buf[512];
	va_list ap;
	va_start(ap, fmt);
	int n = vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	if (n <= 0) {
		return;
	}
	if (n > static_cast<int>(sizeof(buf)) - 1) {
		n = static_cast<int>(sizeof(buf)) - 1;
	}
	if (g_console >= 0) {
		(void)write(g_console, buf, static_cast<size_t>(n));
		(void)write(g_console, "\n", 1);
	}
	(void)write(STDERR_FILENO, buf, static_cast<size_t>(n));
	(void)write(STDERR_FILENO, "\n", 1);
}

io_service_t find_framebuffer(void)
{
	static const char *const names[] = {
		"IOMobileFramebuffer",
		"IOMobileFramebufferService",
		"IOMobileFramebufferLegacy",
	};
	for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
		io_service_t service = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching(names[i]));
		if (service) {
			fb_log("FBEL0: matched service '%s'", names[i]);
			return service;
		}
	}
	return MACH_PORT_NULL;
}

}  // namespace

int main(void)
{
	g_console = open("/dev/console", O_WRONLY | O_NOCTTY);
	fb_log("FBEL0: start pid=%d uid=%d", static_cast<int>(getpid()), static_cast<int>(getuid()));

	io_service_t service = MACH_PORT_NULL;
	for (int attempt = 0; attempt < 60 && !service; attempt++) {
		service = find_framebuffer();
		if (!service) {
			sleep(1);
		}
	}
	if (!service) {
		fb_log("FBEL0: RESULT fail=no-service");
		return 2;
	}

	io_connect_t connection = IO_OBJECT_NULL;
	kern_return_t kr = IOServiceOpen(service, mach_task_self(), 0, &connection);
	fb_log("FBEL0: IOServiceOpen kr=0x%x connection=%u", kr, static_cast<unsigned>(connection));
	IOObjectRelease(service);
	if (kr != KERN_SUCCESS || connection == IO_OBJECT_NULL) {
		fb_log("FBEL0: RESULT fail=open kr=0x%x", kr);
		return 3;
	}

	mach_vm_address_t address = 0;
	mach_vm_size_t size = 0;
	kr = IOConnectMapMemory64(connection, 0, mach_task_self(), &address, &size, kIOMapAnywhere);
	fb_log("FBEL0: IOConnectMapMemory64(type=0) kr=0x%x addr=0x%llx size=%llu",
	    kr, static_cast<unsigned long long>(address), static_cast<unsigned long long>(size));
	if (kr != KERN_SUCCESS || address == 0 || size < kFbRowBytes * 4u) {
		fb_log("FBEL0: RESULT fail=map kr=0x%x", kr);
		return 4;
	}

	unsigned rowBytes = kFbRowBytes;
	if (size < static_cast<mach_vm_size_t>(rowBytes) * kFbHeight) {
		rowBytes = static_cast<unsigned>(size / kFbHeight) & ~3u;
	}
	volatile uint32_t *fb = reinterpret_cast<volatile uint32_t *>(static_cast<uintptr_t>(address));
	fb_log("FBEL0: RESULT map-ok rowBytes=%u rect=(%u,%u)+%ux%u", rowBytes, kRectX, kRectY, kRectW, kRectH);

	for (unsigned iteration = 0;; iteration++) {
		for (unsigned y = 0; y < kRectH; y++) {
			volatile uint32_t *line = fb + static_cast<size_t>(kRectY + y) * rowBytes / 4u + kRectX;
			for (unsigned x = 0; x < kRectW; x++) {
				line[x] = kRectPixel;
			}
		}
		if (iteration == 0 || iteration % 15 == 0) {
			uint32_t sample = fb[(kRectY + kRectH / 2) * (rowBytes / 4u) + kRectX + kRectW / 2];
			fb_log("FBEL0: write iteration=%u sample=0x%08x", iteration, sample);
		}
		sleep(kRefreshSeconds);
	}
}
