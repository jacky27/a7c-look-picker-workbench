/* a7c-look-ui2.so - on-camera LOOK picker overlay for ILCE-7C FW 2.00.
 * Loaded by the RAM loader into im.elf, attaches on the native UI thread.
 * Draws with owned Sony widgets; reads MENU/touch read-only; applies a slot
 * through zvc_fl4_a7c.ko with write(0x7E5D, {0x7E5D, packed, slot}, 12).
 *
 * Layout (current):
 *   left 152 px strip = [上一页] + 5 rows + [下一页] + [page card 1/4]
 *   top left  ( 原色 ) = slot 0 (look off), overlay stays
 *   top right ( 离开 ) = leave the overlay, back to the native UI
 *   bottom full width = 弱 ==O== 强  strength slider (1..10)
 *   everything else is left unpainted so the live view shows through.
 *   18 looks over 4 pages (5/5/5/3); the last page's spare rows collapse to 0x0.
 */
#define _GNU_SOURCE
#include "look_menu.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef A7C_SIM
/* Host simulator (sim/): the Sony SDK and the 0x7E5D channel are faked, the
 * rest of this file -- state machine wiring, draw code, hit tests -- is the
 * same code that ships. See sim/README.md. */
#include "sim_hal.h"
#define syscall(...) sim_syscall(__VA_ARGS__)
#else
#include <dlfcn.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#endif

#ifndef LOOK_HOLD_MS
#define LOOK_HOLD_MS 2000
#endif

/* Slider drags must not hammer the kernel: one FD_APPLY per 110 ms while held. */
#define APPLY_THROTTLE_MS 110u

typedef void (*ctor_fn)(void *);
typedef void (*unary_fn)(void *);
typedef void (*bool_fn)(void *, int);
typedef void (*layer_id_fn)(void *, const uint32_t *);
#ifdef A7C_SIM
typedef void (*size_fn)(void *, float, float);      /* aapcs does not exist on x86 */
#else
typedef void (*size_fn)(void *, float, float) __attribute__((pcs("aapcs")));
#endif
typedef void (*position_fn)(void *, const float *);
typedef void (*text_fn)(void *, const char *);
typedef void (*color_fn)(void *, const unsigned char *);
typedef uint32_t (*id_fn)(const char *);
typedef void *(*create_layer_fn)(void *, const uint32_t *);
typedef void (*mouse_position_fn)(const void *, unsigned char, short *, short *);
typedef int (*mouse_state_fn)(const void *, unsigned char, unsigned char);
typedef void (*font_fn)(void *, uint32_t);
typedef void *(*key_inst_fn)(void);
typedef int (*event_status_fn)(void *, int, int, void *);

static key_inst_fn get_instance_fn;
static event_status_fn event_status;

#define MENU_EVENT 0x150100f0

static int menu_pressed(void *keys) {
    if (!event_status) return -1;
    return event_status(keys, 2, MENU_EVENT, 0);
}

static uint32_t now_ms(void) {
#ifdef A7C_SIM
    return (uint32_t)sim_now_ms();          /* virtual clock the driver advances */
#else
    struct timespec t;
    if (syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &t)) return 0;
    return (uint32_t)((uint64_t)t.tv_sec * 1000u + (unsigned)t.tv_nsec / 1000000u);
#endif
}

#define NEUTRAL_WORD (9u | (9u << 5) | (9u << 10) | (9u << 15) | (0u << 20) | (10u << 24))

/* Widget slot indices, kept in one place so the arrays never drift.
 *
 * Two different edge treatments, per the brief:
 *   - the corner keys (关 / 原) are BARE: a single flat slab, no rim at all
 *   - the paging keys are FRAMED: a 1 px outline, drawn as a slightly larger
 *     panel in the rule colour with the fill panel on top of it. GEN_Panel has
 *     no border property, so an outline is just two rectangles.
 * The knob keeps a single soft halo. The track is 10 segments that light up one
 * per strength step, which is the only readout of the value. */
#define P_PREV       (LOOK_VISIBLE + 0)
#define P_PREV_FRAME (LOOK_VISIBLE + 1)
#define P_NEXT       (LOOK_VISIBLE + 2)
#define P_NEXT_FRAME (LOOK_VISIBLE + 3)
#define P_EXIT       (LOOK_VISIBLE + 4)    /* 关, bare */
#define P_NATIVE     (LOOK_VISIBLE + 5)    /* 原, bare */
#define P_BAR        (LOOK_VISIBLE + 6)
#define P_KNOB       (LOOK_VISIBLE + 7)
#define P_KNOB_MID   (LOOK_VISIBLE + 8)
#define P_KNOB_GLOW  (LOOK_VISIBLE + 9)
#define P_PAGECARD   (LOOK_VISIBLE + 10)
#define P_PAGECARD_FRAME (LOOK_VISIBLE + 11)
#define P_SEG        (LOOK_VISIBLE + 12)   /* SLIDER_SEGS segment cells */
#define P_RULE       (LOOK_VISIBLE + 12 + SLIDER_SEGS)  /* LOOK_VISIBLE rules */
#define P_COUNT      (P_RULE + LOOK_VISIBLE)
#define RULE(i)      (P_RULE + (i))
#define SEG(i)       (P_SEG + (i))

/* Label slots. No header text: the current look is already marked by the
 * orange bar in the list, so a title block would only repeat it. */
#define L_ROW0   0
#define L_PREV   (LOOK_VISIBLE)
#define L_NEXT   (LOOK_VISIBLE + 1)
#define L_WEAK   (LOOK_VISIBLE + 2)
#define L_STRONG (LOOK_VISIBLE + 3)
#define L_PAGE   (LOOK_VISIBLE + 4)
#define L_EXIT   (LOOK_VISIBLE + 5)
#define L_NATIVE (LOOK_VISIBLE + 6)
#define L_COUNT  (LOOK_VISIBLE + 7)

__attribute__((visibility("default")))
volatile uint32_t a7c_look_dbg_v1[8];

/* FD_APPLY takes the packed adjust word in r1 and the slot in r2: the kernel
 * hook reads the argument registers and never dereferences a buffer. */
static int lay_slot(int slot, uint32_t packed) {
#ifdef A7C_SIM
    int rc = sim_kernel_apply(slot, packed);   /* record it instead of svc #0 */
    a7c_look_dbg_v1[4] = (uint32_t)rc;
    return rc;
#else
    register uint32_t r0 __asm__("r0") = 0x7E5Du;
    register uint32_t r1 __asm__("r1") = packed;
    register uint32_t r2 __asm__("r2") = (uint32_t)(slot < 0 ? 0 : slot);
    register uint32_t r7 __asm__("r7") = 4u; /* __NR_write */
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    a7c_look_dbg_v1[4] = r0;
    return (int)r0;
#endif
}

static struct {
    void *system, *keys, *layer, *ticker, *ticker_layer;
    void *background, *card_border, *bottom_bar;
    void *panels[P_COUNT], *accents[LOOK_VISIBLE];
    void *labels[L_COUNT];
    uint32_t layer_id, ticker_layer_id, tid, started, last_tick, ticks, last_menu, last_touch;
    uint32_t last_apply;
    int attached, running;
    int touch_tracking;      /* 1 = tracking a press */
    int touch_row;
    uintptr_t vtable[42];
    struct look_menu menu;
    char texts[L_COUNT][88];
    ctor_fn widget_ctor, panel_ctor, label_ctor;
    layer_id_fn set_layer;
    position_fn set_position;
    size_fn panel_size, label_size;
    text_fn set_text;
    color_fn set_color;
    bool_fn layer_active, layer_clear, set_animate;
    unary_fn move_last;
    id_fn make_id;
    create_layer_fn create_layer;
    mouse_position_fn mouse_position;
    mouse_state_fn mouse_state;
    font_fn set_font;
} ui;

static void *api(const char *name) {
#ifdef A7C_SIM
    return sim_symbol(name);          /* fake SDK table in sim/sim_sony.c */
#else
    void *p = dlsym(RTLD_DEFAULT, name);
    return p;
#endif
}

static int resolve(void) {
#define API(member, name) do { ui.member = (void *)api(name); if (!ui.member) return -1; } while (0)
    API(widget_ctor, "_ZN2ux6wgtsys6WidgetC1Ev");
    API(panel_ctor, "_ZN9GEN_PanelC1Ev");
    API(label_ctor, "_ZN9GEN_LabelC1Ev");
    API(set_layer, "_ZN2ux6wgtsys6Widget10setLayerIDERKNS_4core2IDE");
    API(set_position, "_ZN2ux6wgtsys6Widget11setLocalPosERKNS_4core7Vector2E");
    API(panel_size, "_ZN9GEN_Panel7setSizeEff");
    API(label_size, "_ZN9GEN_Label7setSizeEff");
    API(set_text, "_ZN9GEN_Label13setTextDirectEPKc");
    API(set_font, "_ZN9GEN_Label7setFontEj");
    API(set_color, "_ZN9GEN_Panel14setColorDirectERKN6stella6CColorE");
    API(layer_active, "_ZN2ux6wgtsys5Layer9setActiveEb");
    API(layer_clear, "_ZN2ux6wgtsys5Layer8setClearEb");
    API(set_animate, "_ZN2ux6wgtsys10WidgetBase10setAnimateEb");
    API(move_last, "_ZN2ux6wgtsys9LayerBase8moveLastEv");
    API(make_id, "_ZN2ux4core2ID5genIDEPKc");
    API(create_layer, "_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE");
    API(mouse_position, "_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_");
    API(mouse_state, "_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh");
#undef API
    event_status = (event_status_fn)api("_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent");
    if (!event_status) return -1;
    get_instance_fn = (key_inst_fn)api("_ZN10InfraInput11GetInstanceEv");
    if (!get_instance_fn) return -1;
    return 0;
}

/* Touch trace: appended to a file so the host can read it over FileControl,
 * which needs no service terminal. Capped so it can never grow unbounded. */
#define TRACE_PATH "/setting/zvc/look-touch.log"
#define ADJ_PATH   "/setting/zvc/look-adj.log"
#define O_WRONLY_CREAT_APPEND 0x441  /* O_WRONLY | O_CREAT | O_APPEND */

static int trace_fd = -2;
static unsigned trace_lines;

static void trace_event(int state, int x, int y) {
    if (trace_lines >= 240) return;
    if (trace_fd == -2) {
        trace_fd = (int)syscall(SYS_open, TRACE_PATH, O_WRONLY_CREAT_APPEND, 0644);
        trace_lines = 0;
    }
    if (trace_fd < 0) return;
    char buf[80];
    int n = snprintf(buf, sizeof buf, "s=%d x=%d y=%d v=%d t=%d b=%d p=%d st=%d\n",
                     state, (int)x, (int)y, ui.menu.visible, ui.menu.touching,
                     ui.menu.btn, ui.menu.page, ui.menu.strength);
    if (n > 0) syscall(SYS_write, trace_fd, buf, (unsigned)n);
    trace_lines++;
}

/* Written once per slider release, so the host can recover the chosen value. */
static void log_adj(void) {
    int fd = (int)syscall(SYS_open, ADJ_PATH, O_WRONLY_CREAT_APPEND, 0644);
    if (fd < 0) return;
    char buf[48];
    int n = snprintf(buf, sizeof buf, "slot=%d st=%d\n", ui.menu.sel, ui.menu.strength);
    if (n > 0) syscall(SYS_write, fd, buf, (unsigned)n);
    syscall(SYS_close, fd);
}

static void place(void *w, int label, int x, int y, int width, int height) {
    const float xy[2] = {(float)x, (float)y};
    ui.set_position(w, xy);
    (label ? ui.label_size : ui.panel_size)(w, (float)width, (float)height);
}

static void *make(int label) {
    void *p = calloc(1, label ? 0x400u : 0x200u);
    if (!p) return 0;
    (label ? ui.label_ctor : ui.panel_ctor)(p);
    if (label) {
        static const uint32_t attributes[6] = {0x02076000, 0x0207a00f, 0x0207a000,
                                               0x02066027, 0x02076002, 0xffffffff};
        memcpy((unsigned char *)p + 0x2b4, attributes, sizeof attributes);
        ui.set_font(p, attributes[0]);
        if (!*(void **)((unsigned char *)p + 0x1f4)) return 0;
    }
    ui.set_layer(p, &ui.layer_id);
    return p;
}

/* Surfaces at 30% black (alpha 77 = 255 * 0.30). Everything the overlay is made
 * of -- plate, rows, paging keys, corner keys, page card -- uses the SAME fill,
 * so the picture shows through uniformly and no control is a different density
 * from another.
 *
 * 30% is the readable floor, not a taste call. Compositing is
 *   shown = fill * a + picture * (1 - a)
 * so over a blown-out frame the panel climbs toward white and takes the label
 * with it:
 *
 *   15% (a38)  -> panel ~217, white text 1.2:1  -- labels vanish over snow
 *   30% (a77)  -> panel ~179,
 *   37% (a160) -> panel ~ 94 ... see the table in docs/07-ui-spec.md
 *
 * The 1 px rule still does the separating: over a black frame it sits +65 above
 * the panel, over a white frame -34 below it, so it inverts with the background
 * and keeps working at any density. */
#define A_PANEL 77            /* 30% black */
#define A_LINE 110            /* rules and frames */

static const unsigned char C_BG[4] = {0, 0, 0, A_PANEL};       /* plate under the list */
static const unsigned char C_BORDER[4] = {150, 160, 175, 90};  /* plate right edge */
static const unsigned char C_CELL[4] = {0, 0, 0, A_PANEL};     /* idle row */
static const unsigned char C_CELL_SEL[4] = {26, 12, 4, 58};    /* current row, warm */
static const unsigned char C_CELL_PRESSED[4] = {234, 114, 36, 170};
static const unsigned char C_ACCENT[4] = {234, 106, 28, 255};
/* "You were using this one." Only shown while the look is OFF (sel == 0), so a
 * row can never be both current and remembered. Dim orange -- same hue as the
 * live marker, a third of the weight, so it reads as a memory rather than a
 * selection. Without it, pressing 原色 left 18 rows with no marking at all and
 * no way back except hunting through 4 pages. */
static const unsigned char C_ACCENT_IDLE[4] = {234, 106, 28, 90};
static const unsigned char C_MUTED[4] = {150, 160, 175, 80};
static const unsigned char C_SEG_OFF[4] = {34, 39, 48, 232};
static const unsigned char C_DISABLED[4] = {26, 30, 37, 70};

/* An empty slot: the same outline as a real row, but a much fainter fill so it
 * reads as "nothing here" rather than "a dim look". Kept at the same size so
 * the column keeps its rhythm and the grid does not end raggedly. */

/* Every surface is the same density now, so chrome is no longer identified by
 * being more solid -- it is identified by its frame. */
static const unsigned char C_CHROME[4] = {0, 0, 0, A_PANEL};

/* The rule between two rows, and the outline around the paging keys. A single
 * 1 px line has to work on both extremes, so its alpha is tuned by measurement:
 *     over a black frame -> +65 levels (clearly a line, not a glow)
 *     over a white frame -> -34 levels (visible, still darker than the text)
 * At alpha 200 it read as a lit bar on dark backgrounds and looked dirty. */
static const unsigned char C_RULE[4] = {150, 160, 175, A_LINE};
static const unsigned char C_RULE_HOT[4] = {234, 106, 28, A_LINE};

/* The knob keeps a soft halo; nothing else has one any more. */
static const unsigned char C_BAR[4] = {10, 13, 18, 238};
static const unsigned char C_BAR_EDGE[4] = {150, 160, 175, 150};
/* Knob halo layers: same orange, low alpha, wider than the core so the square's
 * corners fade instead of cutting a hard 90 degrees. */
static const unsigned char C_KNOB_GLOW[4] = {234, 106, 28, 70};
static const unsigned char C_KNOB_MID[4] = {234, 106, 28, 150};

static int strength_clamped(void) {
    int s = ui.menu.strength;
    if (s < STRENGTH_MIN) s = STRENGTH_MIN;
    if (s > STRENGTH_MAX) s = STRENGTH_MAX;
    return s;
}

/* Knob centre x for the current strength. */
static int knob_center(void) {
    int span = SLIDER_X1 - SLIDER_X0;
    int steps = STRENGTH_MAX - STRENGTH_MIN;
    return SLIDER_X0 + (strength_clamped() - STRENGTH_MIN) * span / steps;
}

static void strip_text(char *dst, size_t cap, int index) {
    const char *name = look_name(index);
    if (!name) { dst[0] = 0; return; }
    snprintf(dst, cap, "%s", name);
}

static void draw(void) {
    const struct look_menu *m = &ui.menu;
    int top = look_menu_top(m);
    int cur = m->sel > 0 ? m->sel - 1 : -1;

    /* ---- left strip: the only opaque column ---- */
    place(ui.background, 0, 0, 0, STRIP_X1, 480);
    ui.set_color(ui.background, C_BG);
    place(ui.card_border, 0, STRIP_X1 - 2, 0, 2, 480);
    ui.set_color(ui.card_border, C_BORDER);

    /* ---- two global keys, opposite corners ----
     * 关 leaves the overlay (top right), 原 switches the look off but keeps the
     * overlay stays (top left). Both are BARE slabs: no rim, no halo, same
     * fill as every other surface. Only the paging keys carry an outline. */
    for (int i = 0; i < 2; i++) {
        int x0 = i == 0 ? BTN_EXIT_X0 : BTN_NATIVE_X0;
        int y0 = i == 0 ? BTN_EXIT_Y0 : BTN_NATIVE_Y0;
        int kw = i == 0 ? BTN_EXIT_X1 - BTN_EXIT_X0 : BTN_NATIVE_X1 - BTN_NATIVE_X0;
        int kh = i == 0 ? BTN_EXIT_Y1 - BTN_EXIT_Y0 : BTN_NATIVE_Y1 - BTN_NATIVE_Y0;
        int kcx = x0 + kw / 2;
        int kcy = y0 + kh / 2;
        int pressed = (i == 0 && m->btn == 5) || (i == 1 && m->btn == 6);
        void *core = i == 0 ? ui.panels[P_EXIT]      : ui.panels[P_NATIVE];
        void *lab  = i == 0 ? ui.labels[L_EXIT]      : ui.labels[L_NATIVE];

        place(core, 0, x0, y0, kw, kh);
        /* 原色 is dimmed while the look is already off: nothing left to disable. */
        int idle_off = (i == 1 && m->sel == 0);
        ui.set_color(core, pressed ? C_CELL_PRESSED : (idle_off ? C_DISABLED : C_CELL));

        /* Two-character labels: the label box has to span most of the key or
         * the text is clipped at the right edge. 44 px inside a 56 px key
         * leaves ~6 px of breathing room on each side. */
        place(lab, 1, kcx - 22, kcy - 13, 44, 26);
        ui.set_text(lab, i == 0 ? "离开" : "原色");
    }

    /* ---- paging keys sandwich the list, each with a 1 px outline ----
     * GEN_Panel has no border, so the outline is a frame panel one pixel larger
     * than the fill, drawn underneath. Same rule colour as the row separators,
     * so the paging keys read as part of the same grid. */
    int at_first = m->page <= 0;
    int at_last = m->page + 1 >= look_menu_page_count();
    place(ui.panels[P_PREV_FRAME], 0, 3, BTN_PREV_Y0 - 1, 146,
          BTN_PREV_Y1 - BTN_PREV_Y0 + 2);
    ui.set_color(ui.panels[P_PREV_FRAME], C_RULE);
    place(ui.panels[P_PREV], 0, 4, BTN_PREV_Y0, 144, BTN_PREV_Y1 - BTN_PREV_Y0);
    ui.set_color(ui.panels[P_PREV],
                 m->btn == 1 ? C_CELL_PRESSED : (at_first ? C_DISABLED : C_CHROME));
    place(ui.labels[L_PREV], 1, 4 + 52, BTN_PREV_Y0 + 7, 64, 24);
    ui.set_text(ui.labels[L_PREV], "上一页");

    place(ui.panels[P_NEXT_FRAME], 0, 3, BTN_NEXT_Y0 - 1, 146,
          BTN_NEXT_Y1 - BTN_NEXT_Y0 + 1);
    ui.set_color(ui.panels[P_NEXT_FRAME], C_RULE);
    place(ui.panels[P_NEXT], 0, 4, BTN_NEXT_Y0, 144, BTN_NEXT_Y1 - BTN_NEXT_Y0);
    ui.set_color(ui.panels[P_NEXT],
                 m->btn == 2 ? C_CELL_PRESSED : (at_last ? C_DISABLED : C_CHROME));
    place(ui.labels[L_NEXT], 1, 4 + 52, BTN_NEXT_Y0 + 7, 64, 24);
    ui.set_text(ui.labels[L_NEXT], "下一页");

    /* ---- LOOK_VISIBLE rows ---- */
    for (int row = 0; row < LOOK_VISIBLE; row++) {
        int index = top + row;
        int y = STRIP_Y0 + row * STRIP_STEP;
        /* The last page holds 18 - 15 = 3 looks; the spare rows are collapsed
         * to zero size, together with their separator.
         *
         * They were briefly drawn as full-size "empty slots" (faint fill plus a
         * rule) to stop the column ending raggedly. On a real screen that reads
         * as two extra cells that look clickable but are not -- the client
         * reported exactly that. An absent cell is honest: the list simply has
         * three items on this page. Nothing here is hit-testable either way,
         * since the hit test already rejects index >= LOOK_COUNT. */
        if (index >= LOOK_COUNT) {
            place(ui.panels[row], 0, 8, y, 0, 0);
            place(ui.accents[row], 0, 8, y, 0, 0);
            place(ui.panels[RULE(row)], 0, 8, y, 0, 0);
            ui.texts[L_ROW0 + row][0] = 0;
            ui.set_text(ui.labels[L_ROW0 + row], ui.texts[L_ROW0 + row]);
            continue;
        }
        int pressed = m->selected == row;
        int is_cur = index == cur;
        /* Remembers the last look while the look is off. `last` has existed
         * since v2.0 but was only ever written -- nothing read it, so there was
         * no memory at all, not even within one power cycle. */
        int is_last = m->sel == 0 && m->last > 0 && index == m->last - 1;

        /* The rule fills the 1 px the cell leaves free in its 59 px pitch. */
        place(ui.panels[RULE(row)], 0, STRIP_ROW_X0, y + STRIP_CELL_H,
              STRIP_ROW_X1 - STRIP_ROW_X0, 1);
        ui.set_color(ui.panels[RULE(row)], is_cur ? C_RULE_HOT : C_RULE);

        place(ui.panels[row], 0, STRIP_ROW_X0, y,
              STRIP_ROW_X1 - STRIP_ROW_X0, STRIP_CELL_H);
        ui.set_color(ui.panels[row],
                     pressed ? C_CELL_PRESSED : (is_cur ? C_CELL_SEL : C_CELL));
        place(ui.accents[row], 0, STRIP_ROW_X0, y, STRIP_ACCENT_W, STRIP_CELL_H);
        ui.set_color(ui.accents[row],
                     is_cur ? C_ACCENT : (is_last ? C_ACCENT_IDLE : C_MUTED));
        strip_text(ui.texts[L_ROW0 + row], sizeof ui.texts[0], index);
        place(ui.labels[L_ROW0 + row], 1, STRIP_ROW_X0 + 14,
              y + (STRIP_CELL_H - 24) / 2, STRIP_ROW_X1 - STRIP_ROW_X0 - 22, 24);
        ui.set_text(ui.labels[L_ROW0 + row], ui.texts[L_ROW0 + row]);
    }


    /* ---- bottom bar hosts the strength slider ----
     * The bar is the same slab that used to carry the three hint labels; the
     * hints are gone and the slider fills it. Ten segments, one per step: the
     * lit count reads as the meter, so no digits are needed. */
    place(ui.bottom_bar, 0, BAR_X0, BAR_Y0, BAR_X1 - BAR_X0, BAR_Y1 - BAR_Y0);
    ui.set_color(ui.bottom_bar, C_BAR);
    /* Hairline along the top edge so the bar reads as a slab, not as a smear. */
    place(ui.panels[P_BAR], 0, BAR_X0, BAR_Y0, BAR_X1 - BAR_X0, 1);
    ui.set_color(ui.panels[P_BAR], C_BAR_EDGE);

    /* Page readout card: directly under 下一页, same width as the rows, its own
     * plate so it reads as a separate block from the strength bar on the right. */
    /* The page card is chrome like the paging keys, so it gets the same 1 px
     * outline rather than a denser fill. */
    place(ui.panels[P_PAGECARD_FRAME], 0, PAGE_CARD_X0 - 1, PAGE_CARD_Y0 - 1,
          (PAGE_CARD_X1 - PAGE_CARD_X0) + 2, (PAGE_CARD_Y1 - PAGE_CARD_Y0) + 1);
    ui.set_color(ui.panels[P_PAGECARD_FRAME], C_RULE);
    place(ui.panels[P_PAGECARD], 0, PAGE_CARD_X0, PAGE_CARD_Y0,
          PAGE_CARD_X1 - PAGE_CARD_X0, PAGE_CARD_Y1 - PAGE_CARD_Y0);
    ui.set_color(ui.panels[P_PAGECARD], C_CHROME);

    snprintf(ui.texts[L_PAGE], sizeof ui.texts[L_PAGE], "%d/%d",
             m->page + 1, look_menu_page_count());
    place(ui.labels[L_PAGE], 1, PAGE_LABEL_X, PAGE_LABEL_Y, PAGE_LABEL_W, 22);
    ui.set_text(ui.labels[L_PAGE], ui.texts[L_PAGE]);

    int lit = strength_clamped();
    for (int i = 0; i < SLIDER_SEGS; i++) {
        int x0 = SLIDER_X0 + i * (SLIDER_X1 - SLIDER_X0) / SLIDER_SEGS;
        int x1 = SLIDER_X0 + (i + 1) * (SLIDER_X1 - SLIDER_X0) / SLIDER_SEGS;
        place(ui.panels[SEG(i)], 0, x0, SLIDER_TRACK_Y - 4,
              x1 - x0 - SLIDER_SEG_GAP, 8);
        ui.set_color(ui.panels[SEG(i)], i < lit ? C_ACCENT : C_SEG_OFF);
    }

    /* Knob: halo then core, same trick as the two keys. */
    int cx = knob_center();
    /* Square knob, three concentric layers. GEN_Panel has no corner radius, so
     * the two softer outer layers are what make the corners read as rounded --
     * the same trick the segment blocks use, at a squarer aspect ratio. */
    place(ui.panels[P_KNOB_GLOW], 0, cx - KNOB_SIZE / 2 - 4,
          SLIDER_TRACK_Y - KNOB_SIZE / 2 - 4, KNOB_SIZE + 8, KNOB_SIZE + 8);
    ui.set_color(ui.panels[P_KNOB_GLOW], C_KNOB_GLOW);
    place(ui.panels[P_KNOB_MID], 0, cx - KNOB_SIZE / 2 - 2,
          SLIDER_TRACK_Y - KNOB_SIZE / 2 - 2, KNOB_SIZE + 4, KNOB_SIZE + 4);
    ui.set_color(ui.panels[P_KNOB_MID], C_KNOB_MID);
    place(ui.panels[P_KNOB], 0, cx - KNOB_SIZE / 2, SLIDER_TRACK_Y - KNOB_SIZE / 2,
          KNOB_SIZE, KNOB_SIZE);
    ui.set_color(ui.panels[P_KNOB], m->dragging ? C_CELL_PRESSED : C_ACCENT);

    place(ui.labels[L_WEAK], 1, WEAK_LABEL_X, SLIDER_TRACK_Y - 12,
          WEAK_LABEL_W, 24);
    ui.set_text(ui.labels[L_WEAK], "弱");
    place(ui.labels[L_STRONG], 1, STRONG_LABEL_X, SLIDER_TRACK_Y - 12,
          STRONG_LABEL_W, 24);
    ui.set_text(ui.labels[L_STRONG], "强");
}

static void show(int active) {
    if (active) {
        ui.move_last(ui.layer);
        ui.layer_active(ui.layer, 1);
    } else {
        ui.layer_active(ui.layer, 0);
    }
}

static void tick(void *self);

int a7c_look_attach_v1(void *system, unsigned tid);

__attribute__((visibility("default")))
int a7c_look_attach_v1(void *system, unsigned tid) {
    if (ui.attached || !system || (uintptr_t)system < 0x10000u ||
        tid != (uint32_t)syscall(SYS_gettid)) return -1;
    if (resolve()) return -2;
    ui.system = system;
    ui.tid = tid;
    ui.keys = get_instance_fn();
    if (!ui.keys || (uintptr_t)ui.keys < 0x10000u || menu_pressed(ui.keys) < 0) return -3;
    look_menu_init(&ui.menu);

    ui.layer_id = ui.make_id("A7C_LOOK_PICK_V3");
    ui.layer = ui.create_layer(system, &ui.layer_id);
    if (!ui.layer) return -4;
    ui.layer_active(ui.layer, 0);
    ui.layer_clear(ui.layer, 1);

    ui.background = make(0);
    ui.card_border = make(0);
    ui.bottom_bar = make(0);
    if (!ui.background || !ui.card_border || !ui.bottom_bar) return -5;
    for (int i = 0; i < LOOK_VISIBLE; i++) {
        ui.panels[i] = make(0);
        ui.accents[i] = make(0);
        if (!ui.panels[i] || !ui.accents[i]) return -5;
    }
    for (int i = LOOK_VISIBLE; i < P_COUNT; i++) {
        ui.panels[i] = make(0);
        if (!ui.panels[i]) return -5;
    }
    for (int i = 0; i < L_COUNT; i++) {
        ui.labels[i] = make(1);
        if (!ui.labels[i]) return -5;
    }

    ui.ticker = calloc(1, 0x200u);
    if (!ui.ticker) return -5;
    if (!ui.widget_ctor) return -5;
    ui.widget_ctor(ui.ticker);
    uintptr_t *original = *(uintptr_t **)ui.ticker;
    uintptr_t expected = (uintptr_t)api("_ZN2ux6wgtsys10WidgetBase9onAnimateEv");
    if (!original || !expected || original[32] != expected) return -6;
    memcpy(ui.vtable, original - 2, sizeof ui.vtable);
    ui.vtable[34] = (uintptr_t)tick;
    *(uintptr_t **)ui.ticker = ui.vtable + 2;

    ui.ticker_layer_id = ui.make_id("A7C_LOOK_PICK_TICK_V3");
    ui.ticker_layer = ui.create_layer(system, &ui.ticker_layer_id);
    if (!ui.ticker_layer) return -4;
    ui.layer_clear(ui.ticker_layer, 0);
    ui.set_layer(ui.ticker, &ui.ticker_layer_id);
    ui.layer_active(ui.ticker_layer, 1);

    ui.attached = ui.running = 1;
    ui.set_animate(ui.ticker, 1);
    return 0;
}

/* Push the current slot + strength into the kernel. */
static void apply_now(void) {
    uint32_t packed = (NEUTRAL_WORD & 0x00FFFFFFu) |
                      ((uint32_t)strength_clamped() << 24);
    int rc = lay_slot(ui.menu.sel, packed);
    a7c_look_dbg_v1[3] = (uint32_t)ui.menu.sel;
    if (rc) a7c_look_dbg_v1[7]++;
    else a7c_look_dbg_v1[6]++;
}

static void handle_change(unsigned change, uint32_t now) {
    if (change & LOOK_APPLIED) {
        apply_now();
        ui.last_apply = now;
    } else if (change & LOOK_ADJUSTED) {
        if (now - ui.last_apply >= APPLY_THROTTLE_MS) {
            apply_now();
            ui.last_apply = now;
        }
    }
    if (ui.menu.commit) {
        ui.menu.commit = 0;
        log_adj();
    }
    if (change & LOOK_REDRAW) draw();
    if (change & LOOK_OPENED) show(1);
    if (change & LOOK_CLOSED) show(0);
}

static void tick(void *self) {
    if (!ui.running) return;
    if (self != ui.ticker || (uint32_t)syscall(SYS_gettid) != ui.tid) {
        ui.running = 0;
        return;
    }
    uint32_t now = now_ms();
    if (!ui.started) ui.started = now;
    a7c_look_dbg_v1[5] = ++ui.ticks;
    if (now - ui.last_tick < 15u) return;
    ui.last_tick = now;

    int pressed = menu_pressed(ui.keys);
    if (pressed >= 0) {
        unsigned change = look_menu_hold(&ui.menu, now, pressed == 1 ? 1 : 0);
        if (change & (LOOK_OPENED | LOOK_REDRAW)) draw();
        if (change & LOOK_OPENED) show(1);
        if (change & LOOK_CLOSED) show(0);
    }

    short x = 32767, y = 32767;
    ui.mouse_position(ui.system, 0, &x, &y);
    int state = ui.mouse_state(ui.system, 0, 0);

    if ((uint32_t)state != ui.last_touch) {
        ui.last_touch = (uint32_t)state;
        if (ui.menu.visible && (state == 5 || state == 6)) {
            trace_event(state, x, y);
            a7c_look_dbg_v1[1]++;
            a7c_look_dbg_v1[2] = (uint32_t)(ui.menu.selected + 1);
            unsigned change = look_menu_touch(&ui.menu, state == 5 ? 1 : 0, x, y);
            if (change & (LOOK_APPLIED | LOOK_ADJUSTED)) {
                a7c_look_dbg_v1[3] = (uint32_t)ui.menu.sel;
            }
            handle_change(change, now);
        }
    } else if (ui.menu.visible && ui.menu.dragging) {
        /* The panel only reports 5 (down) / 6 (up); while the finger stays down
         * the state never changes, so the knob has to be polled here. This is
         * what makes the strength slider a real drag instead of a row of taps. */
        unsigned change = look_menu_drag(&ui.menu, x, y);
        if (change) {
            a7c_look_dbg_v1[0]++;   /* proves the panel reports movement while held */
            handle_change(change, now);
        }
    }

}

#ifdef A7C_SIM
/* Read-only window into the overlay state, for the host simulator only.
 * Not compiled into the shipped .so. */
__attribute__((visibility("default")))
const struct look_menu *a7c_sim_menu(void) { return &ui.menu; }

/* Wipe the overlay's statics so one host process can start over as if the
 * camera had just booted. On a real body only a cold boot does this. */
__attribute__((visibility("default")))
void a7c_sim_reset(void) {
    memset(&ui, 0, sizeof ui);
    trace_fd = -2;
    trace_lines = 0;
}
#endif
