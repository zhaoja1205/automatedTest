/*
 * stubs/stub.h — runtime binary patching for the cdi_br24h128.c unit-test
 * harness (Module3.1.1), skill §3.4 (Round-4 fallback).
 *
 * The Stub class makes a target function's code page writable via mprotect and
 * replaces the function entry with a `mov rax, <replacement>; jmp rax`
 * trampoline. On destruction it restores the original bytes (RAII), so
 * patches never leak across tests.
 *
 * Constraints (skill §3.4):
 *   - the UUT must be compiled with -O0 so static functions are not inlined;
 *   - the stub object must be a local variable of the single test that needs
 *     it (RAII scope), never shared across tests;
 *   - the replacement function must have the exact signature of the target;
 *   - the target argument MUST be the address value itself (UT_Addr_X()),
 *     not the address-exporting function — the `void*` parameter makes the
 *     wrong usage a compile error.
 *
 * NOTE (Module3.1.1): all 30 UUT branches are directly reachable through
 * normal paths + mock failure injection, so no test in this delivery installs
 * a runtime patch; the class is kept for Round-4 availability and documented
 * in docs/uncovered_code_analysis_cdi_br24h128.md (§1 诚实口径).
 */
#ifndef STUB_RUNTIME_PATCH_H
#define STUB_RUNTIME_PATCH_H

#include <cstdint>
#include <cstring>
#include <sys/mman.h>
#include <unistd.h>

class Stub {
public:
    Stub() = default;
    Stub(const Stub&) = delete;
    Stub& operator=(const Stub&) = delete;

    template <typename R>
    void set(void *target, R replacement)
    {
        restore_impl();   /* never double-patch */
        addr_ = target;
        uintptr_t repl = reinterpret_cast<uintptr_t>(replacement);
        uintptr_t page = reinterpret_cast<uintptr_t>(addr_) & ~(uintptr_t)(getpagesize() - 1);
        if (::mprotect(reinterpret_cast<void *>(page), getpagesize(),
                       PROT_READ | PROT_WRITE | PROT_EXEC) != 0) {
            addr_ = nullptr;
            return;
        }
        std::memcpy(saved_, addr_, kPatchLen);
        uint8_t code[kPatchLen];
        code[0] = 0x48;                      /* mov rax, imm64 */
        code[1] = 0xB8;
        std::memcpy(code + 2, &repl, sizeof(repl));
        code[10] = 0xFF;                     /* jmp rax */
        code[11] = 0xE0;
        std::memcpy(addr_, code, kPatchLen);
        __builtin___clear_cache(reinterpret_cast<char *>(addr_),
                                reinterpret_cast<char *>(addr_) + kPatchLen);
        active_ = true;
    }

    ~Stub()
    {
        restore_impl();
    }

private:
    static constexpr size_t kPatchLen = 12;
    uint8_t saved_[kPatchLen] = {0};
    void *addr_ = nullptr;
    bool active_ = false;

    void restore_impl()
    {
        if (!active_ || addr_ == nullptr) {
            active_ = false;
            return;
        }
        std::memcpy(addr_, saved_, kPatchLen);
        __builtin___clear_cache(reinterpret_cast<char *>(addr_),
                                reinterpret_cast<char *>(addr_) + kPatchLen);
        active_ = false;
    }
};

#endif /* STUB_RUNTIME_PATCH_H */
