/* Interpose IORegistryEntryCreateCFProperty so IOPlatformUUID reads return DECLAUDE_FAKE_MACHINE_ID.
   Non-UUID keys fall back to IORegistryEntryCreateCFProperties (not interposed) to avoid dlsym recursion. */
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>

static int is_uuid_key(CFStringRef key) {
    static CFStringRef uuid_key = NULL;
    if (!key || CFGetTypeID(key) != CFStringGetTypeID()) return 0;
    if (!uuid_key) uuid_key = CFStringCreateWithCString(kCFAllocatorDefault, "IOPlatformUUID", kCFStringEncodingUTF8);
    return CFStringCompare(key, uuid_key, 0) == kCFCompareEqualTo;
}

static CFTypeRef my_create(io_registry_entry_t entry, CFStringRef key, CFAllocatorRef allocator, IOOptionBits options) {
    const char *u = getenv("DECLAUDE_FAKE_MACHINE_ID");
    if (u && *u && is_uuid_key(key)) {
        return CFRetain(CFStringCreateWithCString(allocator ? allocator : kCFAllocatorDefault, u, kCFStringEncodingUTF8));
    }
    CFMutableDictionaryRef props = NULL;
    if (IORegistryEntryCreateCFProperties(entry, &props, allocator, options) != kIOReturnSuccess || !props) return NULL;
    CFTypeRef value = CFDictionaryGetValue(props, key);
    CFTypeRef out = value ? CFRetain(value) : NULL;
    CFRelease(props);
    return out;
}

__attribute__((used)) static struct { const void *replacement; const void *replacee; }
_interpose_create __attribute__((section("__DATA,__interpose"))) = { (const void *)&my_create, (const void *)&IORegistryEntryCreateCFProperty };
