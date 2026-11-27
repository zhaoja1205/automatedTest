/*
 * stubs/nvos.h — shadow of the production NVOS kernel-abstraction header for
 * the cdi_br24h128.c unit test (Module3.1.1).
 *
 * Why a shadow is needed
 * ----------------------
 * The production nvos.h (drive-qnx/include/nvos.h) selects nvos_s1_tegra.h /
 * nvos_s3_tegra_safety.h on __linux__, which pull in QNX/Linux kernel log-code
 * headers (nvos_s3_tegra_log.h -> qnx/..., linux/..., core-hos/...) that do not
 * exist in this host build tree.  The UUT only needs the three NvOs memory
 * primitives below; the shadow header declares exactly those with their
 * production signatures (verified against nvos_s3_tegra_safety.h) and leaves
 * the implementation to stubs/mock_dependencies.c (mock-controlled).
 *
 * Scope boundary: no UUT business logic lives here; this models the OS
 * allocation dependency only.
 */
#ifndef STUB_NVOS_H
#define STUB_NVOS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

void *NvOsAlloc(size_t size);
void  NvOsFree(void *ptr);
void  NvOsMemset(void *s, uint8_t c, size_t size);

#ifdef __cplusplus
}
#endif

#endif /* STUB_NVOS_H */
