/*
 * stubs/mock_dependencies.c — implementations of every external dependency of
 * cdi_br24h128.c that the unit-test harness needs to control (Module3.1.1).
 *
 * Provided symbols
 *   - ut_sipl_log0/1        : SIPL log recorder (see stubs/sipl_error.h)
 *   - DevBlkCDII2CPgmr*     : I2C programmer lifecycle + transfers
 *   - NvOsAlloc/NvOsFree/NvOsMemset : NVOS memory primitives (mock-controlled
 *                             allocation-failure injection, production
 *                             signatures from nvos_s3_tegra_safety.h)
 *
 * No UUT business logic lives here; this file models dependencies only.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mock_control.h"
#include "nvos.h"
#include "devblk_cdi.h"
#include "devblk_cdi_i2c.h"

/* ------------------------------------------------------------------------- */
/* MockControl singleton                                                     */
/* ------------------------------------------------------------------------- */
static MockControl gMock;

void mock_reset(void)
{
    memset(&gMock, 0, sizeof(gMock));
    gMock.i2c_read_ret = NVMEDIA_STATUS_OK;
    gMock.i2c_readu8_ret = NVMEDIA_STATUS_OK;
}

MockControl *mock_get(void)
{
    return &gMock;
}

/* ------------------------------------------------------------------------- */
/* SIPL log recorder                                                         */
/* ------------------------------------------------------------------------- */
static void log_store(const char *kind, const char *msg)
{
    if (kind != NULL) {
        snprintf(gMock.last_log_kind, sizeof(gMock.last_log_kind), "%s", kind);
    }
    if (msg != NULL) {
        snprintf(gMock.last_log_msg, sizeof(gMock.last_log_msg), "%s", msg);
    }
    gMock.log_count++;
}

void ut_sipl_log0(const char *kind, const char *msg)
{
    log_store(kind, msg);
}

void ut_sipl_log1(const char *kind, const char *msg, long v1)
{
    char buf[MOCK_LOG_MSG_MAX];
    snprintf(buf, sizeof(buf), "%s [%ld]", (msg != NULL) ? msg : "", v1);
    log_store(kind, buf);
}

/* ------------------------------------------------------------------------- */
/* I2C programmer                                                            */
/* ------------------------------------------------------------------------- */
static int gI2cPgmrToken;

DevBlkCDII2CPgmr
DevBlkCDII2CPgmrCreate(
    DevBlkCDIDevice *handle,
    const uint8_t addrLength,
    const uint8_t dataLength)
{
    (void)handle;
    (void)addrLength;
    (void)dataLength;
    gMock.i2c_pgmr_create_count++;
    if (gMock.i2c_pgmr_create_fail) {
        gMock.i2c_pgmr_create_fail = 0;
        return NULL;
    }
    return (DevBlkCDII2CPgmr)&gI2cPgmrToken;
}

void
DevBlkCDII2CPgmrDestroy(
    DevBlkCDII2CPgmr i2cProgrammer)
{
    (void)i2cProgrammer;
    gMock.i2c_pgmr_destroy_count++;
}

NvMediaStatus
DevBlkCDII2CPgmrReadBlock(
    DevBlkCDII2CPgmr i2cProgrammer,
    const uint16_t address,
    const uint16_t dataLength,
    uint8_t *dataBuff)
{
    (void)i2cProgrammer;
    gMock.i2c_read_call_count++;
    gMock.i2c_read_last_addr = address;
    gMock.i2c_read_last_len = dataLength;

    if (dataBuff != NULL && gMock.i2c_read_len > 0u) {
        uint16_t n = (dataLength < gMock.i2c_read_len) ? dataLength : gMock.i2c_read_len;
        if (n > MOCK_I2C_READ_MAX) {
            n = (uint16_t)MOCK_I2C_READ_MAX;
        }
        const uint8_t *src = gMock.i2c_read_data;
        if ((gMock.i2c_read_use_data2_on_call2 != 0) &&
            (gMock.i2c_read_call_count == 2)) {
            src = gMock.i2c_read_data2;
        }
        memcpy(dataBuff, src, n);
    }

    if ((gMock.i2c_read_fail_on_call != 0) &&
        (gMock.i2c_read_call_count == gMock.i2c_read_fail_on_call)) {
        return gMock.i2c_read_ret;
    }
    return NVMEDIA_STATUS_OK;
}

NvMediaStatus
DevBlkCDII2CPgmrReadUint8(
    DevBlkCDII2CPgmr i2cProgrammer,
    const uint16_t address,
    uint8_t *data)
{
    (void)i2cProgrammer;
    (void)address;
    gMock.i2c_readu8_call_count++;
    if (data != NULL) {
        *data = gMock.i2c_readu8_data;
    }
    if ((gMock.i2c_readu8_fail_on_call != 0) &&
        (gMock.i2c_readu8_call_count == gMock.i2c_readu8_fail_on_call)) {
        return gMock.i2c_readu8_ret;
    }
    return NVMEDIA_STATUS_OK;
}

/* ------------------------------------------------------------------------- */
/* NVOS memory primitives (mock-controlled)                                  */
/* ------------------------------------------------------------------------- */
void *NvOsAlloc(size_t size)
{
    if (gMock.alloc_fail) {
        gMock.alloc_fail = 0;   /* fail exactly once */
        return NULL;
    }
    return calloc(1, size);
}

void NvOsFree(void *ptr)
{
    free(ptr);
}

void NvOsMemset(void *s, uint8_t c, size_t size)
{
    memset(s, c, size);
}
