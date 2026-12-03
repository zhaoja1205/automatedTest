/*
 * stubs/log_utils.h — shadow of the production logging header for the
 * cdi_br24h128.c unit test (Module3.1.1).
 *
 * The production tree has no log_utils.h available for this host build; the
 * UUT only *includes* it (under #if !NV_IS_SAFETY) and never uses any of its
 * LOG_* macros — all error logging goes through SIPL_LOG_* (stubs/sipl_error.h
 * -> MockControl recorder).  The macros below are therefore compiled out.
 */
#ifndef STUB_LOG_UTILS_H
#define STUB_LOG_UTILS_H

#define LOG_DBG(...)  ((void)0)
#define LOG_INFO(...) ((void)0)
#define LOG_MSG(...)  ((void)0)

#endif /* STUB_LOG_UTILS_H */
