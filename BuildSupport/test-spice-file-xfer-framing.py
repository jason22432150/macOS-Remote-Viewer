#!/usr/bin/env python3
"""Compile the actual patched file-xfer emitter against a recording queue.

The wire structures below match spice-protocol's packed 20-byte agent header
and 12-byte file-data header; a real linked build still uses upstream headers.
A complete data record must fit a single VDI chunk even if guest clipboard
control resets its partial-message state between chunks.
"""
import argparse
import importlib.util
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("candidate", HERE / "spice-receive-candidate.py")
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)

PRELUDE = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
typedef uint32_t guint32;
typedef int gint;
typedef size_t gsize;
typedef char gchar;
typedef struct { int unused; } SpiceMainChannel;
typedef struct __attribute__((packed)) {
    uint32_t protocol, type;
    uint64_t opaque;
    uint32_t size;
} VDAgentMessage;
typedef struct __attribute__((packed)) {
    uint32_t id;
    uint64_t size;
} VDAgentFileXferDataMessage;
#define VD_AGENT_MAX_DATA_SIZE 2048
#define VD_AGENT_FILE_XFER_DATA 12
#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define G_STATIC_ASSERT(x) _Static_assert(x, #x)
#define g_return_if_fail(x) do { if (!(x)) return; } while (0)
#define SPICE_CHANNEL(x) (x)
#define FALSE 0
static unsigned char expected[65536], received[65536];
static size_t offset, records, wakes;
static void spice_channel_wakeup(SpiceMainChannel *channel, int flag) {
    assert(channel != NULL && flag == 0);
    wakes++;
}
static void agent_msg_queue_many(SpiceMainChannel *channel, int type,
                                 const void *data, ...) {
    assert(channel != NULL && type == VD_AGENT_FILE_XFER_DATA);
    const VDAgentFileXferDataMessage *header = data;
    va_list args;
    va_start(args, data);
    const gsize header_size = va_arg(args, gsize);
    const char *payload = va_arg(args, const char *);
    const gsize size = va_arg(args, gsize);
    (void)va_arg(args, void *);
    va_end(args);
    assert(header_size == sizeof(*header) && header->id == 123);
    assert(header->size == size);
    if (sizeof(VDAgentMessage) + header_size + size > VD_AGENT_MAX_DATA_SIZE) {
        fprintf(stderr, "fragmented wire record: %zu bytes\n", sizeof(VDAgentMessage) + header_size + size);
        exit(3);
    }
    assert(offset + size <= sizeof(received));
    if (size) { assert(payload); memcpy(received + offset, payload, size); }
    offset += size;
    records++;
}
'''
MAIN = r'''
static void check(gint size) {
    SpiceMainChannel channel = {0};
    offset = records = wakes = 0;
    memset(received, 0, sizeof(received));
    for (size_t i = 0; i < sizeof(expected); ++i)
        expected[i] = (unsigned char)(i * 83U + i / 29U);
    file_xfer_queue_msg_to_agent(&channel, 123, (char *)expected, size);
    const size_t cap = VD_AGENT_MAX_DATA_SIZE - sizeof(VDAgentMessage) - sizeof(VDAgentFileXferDataMessage);
    assert(offset == (size_t)size && wakes == 1);
    assert(records == (size ? ((size_t)size + cap - 1) / cap : 1));
    assert(memcmp(received, expected, (size_t)size) == 0);
}
int main(void) {
    check(0); check(1); check(2016); check(2017); check(4096); check(65536);
    puts("MRV_FILE_XFER_SINGLE_RECORD_OK");
}
'''

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    import tomllib
    lock = tomllib.loads((HERE / "lockfile.toml").read_text())["spice_gtk"]
    archive = args.archive.read_bytes()
    candidate.audit.verify_digest(archive, lock["upstream_sha256"])
    sources = candidate.audit.read_source_files(archive, lock["version"].split("_", 1)[0])
    code = candidate.patch_agent(sources["src/channel-main.c"].decode())
    start = code.index("static void file_xfer_queue_msg_to_agent(")
    end = code.index("\nstatic void file_xfer_read_async_cb(", start)
    func = code[start:end]
    with tempfile.TemporaryDirectory(prefix="mrv-xfer-") as d:
        src, binary = Path(d) / "framing.c", Path(d) / "framing"
        src.write_text(PRELUDE + func + MAIN)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)

if __name__ == "__main__":
    main()
