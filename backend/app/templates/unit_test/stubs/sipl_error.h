/*
 * stubs/sipl_error.h — shadow of the production SIPL error/log header for the
 * cdi_br24h128.c unit test (Module3.1.1).
 *
 * Why a shadow is needed
 * ----------------------
 * The production header (samples/nvmedia/nvsipl/devblk/common/utils/sipl_error.h)
 * pulls in target-kernel logging headers (nvos_s3_tegra_log.h -> qnx/linux
 * log-code headers) that do not exist in this host build tree.  The UT
 * therefore provides a same-named shadow header that
 *   - supplies NvMediaStatus from the real SDK header (nvmedia_core.h), so all
 *     status codes keep their production values, and
 *   - routes every SIPL_LOG_* macro used by the UUT into the MockControl log
 *     recorder, so error branches become observable/assertable.
 *
 * Scope boundary: this header contains no UUT business logic. It only models a
 * dependency (logging), which is the documented role of a stub header.
 */
#ifndef STUB_SIPL_ERROR_H
#define STUB_SIPL_ERROR_H

#include <stdint.h>
#include <stdbool.h>

/* Real SDK header: keeps production NvMediaStatus enumerator values. */
#include "nvmedia_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Implemented in stubs/mock_dependencies.c — records into the mock control. */
void ut_sipl_log0(const char *kind, const char *msg);
void ut_sipl_log1(const char *kind, const char *msg, long v1);

#ifdef __cplusplus
}
#endif

/* --- macros used by cdi_br24h128.c (exact set verified by grep) ----------- */
#define SIPL_LOG_ERR_STR(msg)               ut_sipl_log0("ERR_STR", (msg))
#define SIPL_LOG_ERR_STR_HEX_UINT(msg, val) ut_sipl_log1("ERR_STR_HEX_UINT", (msg), (long)(val))
#define SIPL_LOG_ERR_STR_INT(msg, val)      ut_sipl_log1("ERR_STR_INT", (msg), (long)(val))

#endif /* STUB_SIPL_ERROR_H */
