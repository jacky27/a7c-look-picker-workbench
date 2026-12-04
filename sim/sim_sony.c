/* Fake camera for src/look_ui.c.
 *
 * The overlay resolves ~20 mangled Sony SDK symbols with dlsym() at attach
 * time and draws by calling them. Here they are implemented for real: every
 * widget keeps its geometry, colour and text, and the scene is serialised so a
 * host renderer can show it. Nothing is stubbed to "do nothing" -- a wrong
 * setLocalPos or a missing setTextDirect shows up in the picture immediately.
 *
 * Not emulated (and cannot be, without the body): depth ordering of the real
 * compositor, font metrics, alpha quality, the 0x7E5D kernel hook.
 */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sim_hal.h"
/* Resolved through -I, not a relative path: the overlay source is read from the
 * main project checkout, so a literal "../overlay/look_menu.h" would not exist.
 * Worse, if both a stale copy and the real header were reachable, the same DLL
 * would end up with two views of struct look_menu -- different offsets, no
 * compile error, garbage scene. */
#include "look_menu.h"

extern int a7c_look_attach_v1(void *system, unsigned tid);
extern const struct look_menu *a7c_sim_menu(void);
extern void a7c_sim_reset(void);
extern volatile uint32_t a7c_look_dbg_v1[8];

#define MAX_NODES 96
#define MAX_LAYERS 8
#define SIM_TID 4242u
#define FAKE_SYSTEM ((void *)0x100000)
#define FAKE_KEYS ((void *)0x200000)

typedef struct {
    void *self;
    int kind;                 /* 1 = GEN_Panel, 2 = GEN_Label */
    float x, y, w, h;
    unsigned char rgba[4];
    char text[96];
    uint32_t font;
    void *layer;
} node_t;

typedef struct {
    uint32_t id;
    int active;
    int clear;
} layer_t;

static node_t g_nodes[MAX_NODES];
static int g_ncount;
static layer_t g_layers[MAX_LAYERS];
static int g_lcount;

static unsigned g_now;
static int g_menu_down, g_touch_state;
static short g_touch_x = 32767, g_touch_y = 32767;
static void *g_ticker;
static void (*g_tick)(void *);
static int g_attach_rc = -99;

static int g_applies;
static int g_last_slot = -1;
static uint32_t g_last_packed;

static uintptr_t g_widget_vt[48];
static uintptr_t g_panel_vt[8];
static uintptr_t g_label_vt[8];

static node_t *node_of(void *self) {
    for (int i = 0; i < g_ncount; i++)
        if (g_nodes[i].self == self) return &g_nodes[i];
    return NULL;
}

static node_t *node_new(void *self, int kind) {
    if (g_ncount >= MAX_NODES) return NULL;
    node_t *n = &g_nodes[g_ncount++];
    memset(n, 0, sizeof *n);
    n->self = self;
    n->kind = kind;
    n->rgba[0] = 255; n->rgba[1] = 255; n->rgba[2] = 255; n->rgba[3] = 255;
    return n;
}

static layer_t *layer_by_id(const uint32_t *id) {
    for (int i = 0; i < g_lcount; i++)
        if (g_layers[i].id == *id) return &g_layers[i];
    return NULL;
}

/* ---------- the mangled symbols the overlay asks for ---------- */

static void sx_widget_ctor(void *self) {          /* ux::wgtsys::Widget::Widget() */
    *(void ***)self = (void **)&g_widget_vt[2];
    g_ticker = self;                              /* the only Widget it builds */
}

static void sx_base_on_animate(void *self) { (void)self; }  /* WidgetBase::onAnimate() */

static void sx_panel_ctor(void *self) {           /* GEN_Panel::GEN_Panel() */
    *(void ***)self = (void **)&g_panel_vt[2];
    node_new(self, 1);
}

static void sx_label_ctor(void *self) {           /* GEN_Label::GEN_Label() */
    *(void ***)self = (void **)&g_label_vt[2];
    node_new(self, 2);
}

static void sx_set_layer(void *self, const uint32_t *id) {
    node_t *n = node_of(self);
    if (n) n->layer = layer_by_id(id);
}

static void sx_set_local_pos(void *self, const float *xy) {
    node_t *n = node_of(self);
    if (n) { n->x = xy[0]; n->y = xy[1]; }
}

static void sx_panel_size(void *self, float w, float h) {
    node_t *n = node_of(self);
    if (n) { n->w = w; n->h = h; }
}

static void sx_label_size(void *self, float w, float h) {
    node_t *n = node_of(self);
    if (n) { n->w = w; n->h = h; }
}

static void sx_set_text(void *self, const char *s) {
    node_t *n = node_of(self);
    if (!n) return;
    snprintf(n->text, sizeof n->text, "%s", s ? s : "");
}

static void sx_set_font(void *self, uint32_t f) {
    node_t *n = node_of(self);
    if (n) n->font = f;
    /* The overlay probes this member after setFont() and bails out if it is
     * still null (i.e. the label was not initialised). Keep it non-null. */
    *(void **)((unsigned char *)self + 0x1f4) = (void *)0x1f4;
}

static void sx_set_color(void *self, const unsigned char *c) {
    node_t *n = node_of(self);
    if (n) memcpy(n->rgba, c, 4);
}

static void sx_layer_active(void *self, int on) {
    layer_t *l = (layer_t *)self;
    if (l >= g_layers && l < g_layers + MAX_LAYERS) l->active = on ? 1 : 0;
}

static void sx_layer_clear(void *self, int on) {
    layer_t *l = (layer_t *)self;
    if (l >= g_layers && l < g_layers + MAX_LAYERS) l->clear = on ? 1 : 0;
}

static void sx_set_animate(void *self, int on) { (void)self; (void)on; }
static void sx_move_last(void *self) { (void)self; }

static uint32_t g_id_seq = 0x1000;
static uint32_t sx_gen_id(const char *tag) {
    (void)tag;
    return g_id_seq++;
}

static void *sx_create_layer(void *system, const uint32_t *id) {
    (void)system;
    if (g_lcount >= MAX_LAYERS) return NULL;
    layer_t *l = &g_layers[g_lcount++];
    l->id = *id;
    l->active = 0;
    l->clear = 0;
    return l;
}

static void sx_mouse_pos(const void *system, unsigned char pad, short *x, short *y) {
    (void)system; (void)pad;
    if (x) *x = g_touch_x;
    if (y) *y = g_touch_y;
}

static int sx_mouse_state(const void *system, unsigned char a, unsigned char b) {
    (void)system; (void)a; (void)b;
    return g_touch_state;
}

static void *sx_get_instance(void) { return FAKE_KEYS; }

static int sx_get_event_status(void *keys, int a, int b, void *ev) {
    (void)keys; (void)a; (void)b; (void)ev;
    return g_menu_down ? 1 : 0;
}

typedef struct { const char *name; void *fn; } sym_t;

static const sym_t g_syms[] = {
    {"_ZN2ux6wgtsys6WidgetC1Ev", (void *)sx_widget_ctor},
    {"_ZN2ux6wgtsys10WidgetBase9onAnimateEv", (void *)sx_base_on_animate},
    {"_ZN9GEN_PanelC1Ev", (void *)sx_panel_ctor},
    {"_ZN9GEN_LabelC1Ev", (void *)sx_label_ctor},
    {"_ZN2ux6wgtsys6Widget10setLayerIDERKNS_4core2IDE", (void *)sx_set_layer},
    {"_ZN2ux6wgtsys6Widget11setLocalPosERKNS_4core7Vector2E", (void *)sx_set_local_pos},
    {"_ZN9GEN_Panel7setSizeEff", (void *)sx_panel_size},
    {"_ZN9GEN_Label7setSizeEff", (void *)sx_label_size},
    {"_ZN9GEN_Label13setTextDirectEPKc", (void *)sx_set_text},
    {"_ZN9GEN_Label7setFontEj", (void *)sx_set_font},
    {"_ZN9GEN_Panel14setColorDirectERKN6stella6CColorE", (void *)sx_set_color},
    {"_ZN2ux6wgtsys5Layer9setActiveEb", (void *)sx_layer_active},
    {"_ZN2ux6wgtsys5Layer8setClearEb", (void *)sx_layer_clear},
    {"_ZN2ux6wgtsys10WidgetBase10setAnimateEb", (void *)sx_set_animate},
    {"_ZN2ux6wgtsys9LayerBase8moveLastEv", (void *)sx_move_last},
    {"_ZN2ux4core2ID5genIDEPKc", (void *)sx_gen_id},
    {"_ZN2ux6wgtsys12WidgetSystem11createLayerERKNS_4core2IDE", (void *)sx_create_layer},
    {"_ZNK2ux6wgtsys12WidgetSystem24getMousePosInFramebufferEhRsS2_", (void *)sx_mouse_pos},
    {"_ZNK2ux6wgtsys12WidgetSystem13getMouseStateEhh", (void *)sx_mouse_state},
    {"_ZN10InfraInput14GetEventStatusEiiP16_InfraInputEvent", (void *)sx_get_event_status},
    {"_ZN10InfraInput11GetInstanceEv", (void *)sx_get_instance},
};

void *sim_symbol(const char *name) {
    for (unsigned i = 0; i < sizeof g_syms / sizeof g_syms[0]; i++)
        if (!strcmp(g_syms[i].name, name)) return g_syms[i].fn;
    return NULL;
}

/* ---------- driver API (called from Python over ctypes) ---------- */

static void sim_clear(void) {
    memset(g_nodes, 0, sizeof g_nodes);
    memset(g_layers, 0, sizeof g_layers);
    g_ncount = g_lcount = 0;
    g_now = 0;
    g_menu_down = 0;
    g_touch_state = 0;
    g_touch_x = g_touch_y = 32767;
    g_ticker = NULL;
    g_tick = NULL;
    g_applies = 0;
    g_last_slot = -1;
    g_last_packed = 0;
    g_id_seq = 0x1000;
    memset(a7c_look_dbg_v1, 0, sizeof(uint32_t) * 8);
}

__attribute__((visibility("default")))
void sim_init(void) {
    sim_clear();
    a7c_sim_reset();                  /* the overlay's statics survive a DLL reload */
    memset(g_widget_vt, 0, sizeof g_widget_vt);
    memset(g_panel_vt, 0, sizeof g_panel_vt);
    memset(g_label_vt, 0, sizeof g_label_vt);
    g_widget_vt[34] = (uintptr_t)&sx_base_on_animate;  /* slot the overlay probes */
    g_attach_rc = -99;
}

/* Runs the real a7c_look_attach_v1() against the fake system. */
__attribute__((visibility("default")))
int sim_attach(void) {
    g_attach_rc = a7c_look_attach_v1(FAKE_SYSTEM, SIM_TID);
    if (g_attach_rc == 0 && g_ticker) {
        void **vt = *(void ***)g_ticker;
        g_tick = (void (*)(void *))vt[32];
    }
    return g_attach_rc;
}

__attribute__((visibility("default")))
void sim_set_menu(int down) { g_menu_down = down ? 1 : 0; }

/* state: 0 = no touch, 5 = down, 6 = up (same codes the camera reports). */
__attribute__((visibility("default")))
void sim_set_touch(int state, int x, int y) {
    g_touch_state = state;
    g_touch_x = (short)x;
    g_touch_y = (short)y;
}

__attribute__((visibility("default")))
void sim_tick(unsigned now_ms) {
    g_now = now_ms;
    if (g_tick && g_ticker) g_tick(g_ticker);
}

unsigned sim_now_ms(void) { return g_now; }
int sim_kernel_apply(int slot, uint32_t packed) {
    g_applies++;
    g_last_slot = slot;
    g_last_packed = packed;
    return 0;
}

long sim_syscall(long nr, ...) {
    va_list ap;
    va_start(ap, nr);
    long rc = -1;
    switch (nr) {
    case SYS_gettid:
        rc = (long)SIM_TID;
        break;
    case SYS_clock_gettime: {
        (void)va_arg(ap, int);
        void *ts = va_arg(ap, void *);
        if (ts) {
            long *v = (long *)ts;
            v[0] = (long)(g_now / 1000u);
            v[1] = (long)((g_now % 1000u) * 1000000L);
            rc = 0;
        }
        break;
    }
    case SYS_open:      /* /setting/zvc/*.log: no filesystem on the host */
    case SYS_write:
        rc = -1;
        break;
    case SYS_close:
        rc = 0;
        break;
    default:
        break;
    }
    va_end(ap);
    return rc;
}

static void json_escape(const char *s, char *dst, int cap) {
    int o = 0;
    for (; *s && o < cap - 8; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') { dst[o++] = '\\'; dst[o++] = (char)c; }
        else if (c < 0x20) { o += snprintf(dst + o, cap - o, "\\u%04x", c); }
        else dst[o++] = (char)c;
    }
    dst[o] = 0;
}

static int layer_live(const node_t *n) {
    if (!n->layer) return 1;
    const layer_t *l = (const layer_t *)n->layer;
    return l >= g_layers && l < g_layers + MAX_LAYERS ? l->active : 1;
}

/* Scene + state as one JSON object. Python turns this into pixels. */
__attribute__((visibility("default")))
int sim_scene(char *buf, int cap) {
    const struct look_menu *m = a7c_sim_menu();
    int o = 0;
    o += snprintf(buf + o, cap - o,
                  "{\"attach\":%d,\"tick\":%u,\"applies\":%d,\"slot\":%d,\"packed\":%u,"
                  "\"menu\":{\"visible\":%d,\"page\":%d,\"sel\":%d,\"selected\":%d,"
                  "\"strength\":%d,\"btn\":%d,\"dragging\":%d,\"touching\":%d,"
                  "\"mode\":%d,\"field\":%d,\"commit\":%d,\"adj\":[%d,%d,%d,%d,%d]},"
                  "\"dbg\":[%u,%u,%u,%u,%u,%u,%u,%u],\"nodes\":[",
                  g_attach_rc, g_now, g_applies, g_last_slot, g_last_packed,
                  m->visible, m->page, m->sel, m->selected,
                  m->strength, m->btn, m->dragging, m->touching,
                  m->mode, m->field, m->commit,
                  m->adj[0], m->adj[1], m->adj[2], m->adj[3], m->adj[4],
                  a7c_look_dbg_v1[0], a7c_look_dbg_v1[1], a7c_look_dbg_v1[2],
                  a7c_look_dbg_v1[3], a7c_look_dbg_v1[4], a7c_look_dbg_v1[5],
                  a7c_look_dbg_v1[6], a7c_look_dbg_v1[7]);
    int first = 1;
    for (int i = 0; i < g_ncount; i++) {
        const node_t *n = &g_nodes[i];
        if (n->w <= 0 || n->h <= 0 || !layer_live(n)) continue;
        char text[256];
        json_escape(n->text, text, sizeof text);
        o += snprintf(buf + o, cap - o,
                      "%s{\"k\":%d,\"x\":%.1f,\"y\":%.1f,\"w\":%.1f,\"h\":%.1f,"
                      "\"c\":[%u,%u,%u,%u],\"t\":\"%s\"}",
                      first ? "" : ",", n->kind, n->x, n->y, n->w, n->h,
                      n->rgba[0], n->rgba[1], n->rgba[2], n->rgba[3], text);
        first = 0;
    }
    o += snprintf(buf + o, cap - o, "]}");
    return o;
}
