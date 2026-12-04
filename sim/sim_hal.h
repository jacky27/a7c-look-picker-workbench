/* Host-side simulator boundary.
 *
 * Included by src/look_ui.c only when A7C_SIM is defined. Everything that the
 * real build gets from the camera (Sony SDK symbols via dlsym, the kernel
 * channel via svc, syscalls, the monotonic clock) is routed to sim_sony.c.
 * The state machine and the draw code are still the real ones.
 */
#ifndef A7C_SIM_HAL_H
#define A7C_SIM_HAL_H

#include <stdint.h>

/* Fake syscall numbers (values do not matter, only that they differ). */
#define SYS_write 4
#define SYS_open 5
#define SYS_close 6
#define SYS_gettid 224
#define SYS_clock_gettime 263

#define CLOCK_MONOTONIC 1

/* One lookup for every mangled Sony symbol the overlay resolves at run time. */
void *sim_symbol(const char *name);

/* Virtual monotonic clock, advanced by sim_tick(). */
unsigned sim_now_ms(void);

/* The 0x7E5D write(2) into zvc_fl4: recorded, not executed. */
int sim_kernel_apply(int slot, uint32_t packed);

/* Trace/adj logging and gettid all funnel through here in the simulator. */
long sim_syscall(long nr, ...);

#endif
