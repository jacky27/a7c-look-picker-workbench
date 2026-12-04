#include "look_menu.h"

/* Slot order matches zvc_fl4_a7c.ko: slot N == index N-1.
 * Display names follow the upstream tags: code + short Chinese. */
static const char *const look_names[LOOK_COUNT] = {
    "ST 标准",         /* 1  zv1m2-st */
    "PT 人像",         /* 2  zv1m2-pt */
    "NT 中性",         /* 3  zv1m2-nt */
    "FL 胶片",         /* 4  zv1m2-fl */
    "FL2",             /* 5  sony-fl2 */
    "FL3",             /* 6  sony-fl3 */
    "IN 即刻",         /* 7  zv1m2-in */
    "SH 高调",         /* 8  zv1m2-sh */
    "ClassicChrome",   /* 9 */
    "ClassicNeg",      /* 10 */
    "NostalgicNeg",    /* 11 */
    "Astia",           /* 12 */
    "Velvia",          /* 13 */
    "ProNegHi",        /* 14 */
    "ProNegStd",       /* 15 */
    "Provia",          /* 16 */
    "GR_Positive",     /* 17 */
    "GR_Negative"      /* 18 */
};

#define HOLD_MS 2000u
/* 18 looks, no linear "off" row any more: the top-right X sends slot 0. */
#define ITEM_COUNT LOOK_COUNT

const char *look_name(int index) {
    return index >= 0 && index < LOOK_COUNT ? look_names[index] : (const char *)0;
}

int look_menu_page_count(void) {
    return (ITEM_COUNT + LOOK_VISIBLE - 1) / LOOK_VISIBLE;
}

void look_menu_init(struct look_menu *m) {
    m->visible = m->page = m->sel = m->last = 0;
    m->mode = MODE_LIST;
    m->field = F_CONTRAST;
    for (int i = 0; i < ADJ_COUNT; i++) m->adj[i] = ADJ_NEUTRAL;
    m->selected = -1;
    m->touching = 0;
    m->btn = 0;
    m->strength = STRENGTH_DEFAULT;
    m->dragging = 0;
    m->commit = 0;
    m->last_sample = m->hold_started = 0;
    m->have_sample = m->released = m->pending = m->fired = 0;
}

unsigned look_menu_close(struct look_menu *m) {
    if (!m->visible) return 0;
    m->visible = m->touching = 0;
    m->selected = -1;
    m->btn = 0;
    m->dragging = 0;
    return LOOK_CLOSED;
}

unsigned look_menu_hold(struct look_menu *m, unsigned now_ms, int pressed) {
    if (m->have_sample && now_ms - m->last_sample > 250u)
        m->pending = 0;               /* native screen gap: restart the hold */
    m->last_sample = now_ms;
    m->have_sample = 1;
    if (!pressed) {
        m->released = 1;
        m->pending = m->fired = 0;
        return 0;
    }
    if (!m->released || m->fired) return 0;
    if (!m->pending) {
        m->pending = 1;
        m->hold_started = now_ms;
        return 0;
    }
    if (now_ms - m->hold_started < HOLD_MS) return 0;
    m->fired = 1;
    if (m->visible) return look_menu_close(m);
    m->visible = 1;
    m->selected = -1;
    m->btn = 0;
    m->dragging = 0;
    m->touching = 0;
    /* open on the page that holds the current look */
    int idx = m->sel > 0 ? m->sel - 1 : 0;
    m->page = idx / LOOK_VISIBLE;
    return LOOK_OPENED | LOOK_REDRAW;
}

/* Top item index of the current page. */
int look_menu_top(const struct look_menu *m) {
    int max = look_menu_page_count() - 1;
    int page = m->page;
    if (page > max) page = max;
    if (page < 0) page = 0;
    return page * LOOK_VISIBLE;
}

/* Row (0..LOOK_VISIBLE-1) under a point, or -1.
 *
 * The 1 px seam between cells is NOT a dead zone: any y inside the list block
 * resolves to the nearest row. Fingers are imprecise and a 1 px miss used to
 * read as "this row does not respond". */
int look_menu_index_at(int top, int x, int y) {
    if (x < STRIP_X0 || x >= STRIP_X1) return -1;
    if (y < STRIP_Y0 || y >= STRIP_Y0 + LOOK_VISIBLE * STRIP_STEP) return -1;
    int row = (y - STRIP_Y0) / STRIP_STEP;
    int index = top + row;
    return index >= 0 && index < ITEM_COUNT ? index : -1;
}

/* Map a slider x coordinate onto strength 1..10. */
int look_menu_strength_at(int x) {
    const int span = SLIDER_X1 - SLIDER_X0;
    if (x <= SLIDER_X0) return STRENGTH_MIN;
    if (x >= SLIDER_X1) return STRENGTH_MAX;
    int v = STRENGTH_MIN + (x - SLIDER_X0) * (STRENGTH_MAX - STRENGTH_MIN) / span;
    if (v < STRENGTH_MIN) v = STRENGTH_MIN;
    if (v > STRENGTH_MAX) v = STRENGTH_MAX;
    return v;
}

/* Apply a list item: 0..17 selects that look. */
unsigned look_menu_pick(struct look_menu *m, int index) {
    if (index < 0 || index >= ITEM_COUNT) return LOOK_REDRAW;
    m->sel = m->last = index + 1;
    return LOOK_APPLIED | LOOK_REDRAW;
}

/* The adjust track spans ADJ_MIN..ADJ_MAX -- 19 values over the same 360 px the
 * 10 strength segments use. 19 does not divide into 10 segments evenly, which
 * is exactly why adjust mode draws a continuous rail instead of segments. */
int look_menu_adjust_at(int x) {
    const int span = SLIDER_X1 - SLIDER_X0;
    if (x <= SLIDER_X0) return ADJ_MIN;
    if (x >= SLIDER_X1) return ADJ_MAX;
    int v = ADJ_MIN + (x - SLIDER_X0) * (ADJ_MAX - ADJ_MIN) / span;
    if (v < ADJ_MIN) v = ADJ_MIN;
    if (v > ADJ_MAX) v = ADJ_MAX;
    return v;
}

const char *look_field_name(int field) {
    switch (field) {
    case F_CONTRAST:   return "对比度";
    case F_SATURATION: return "饱和度";
    case F_HIGHLIGHT:  return "高光";
    case F_SHADOW:     return "阴影";
    case F_FADE:       return "淡出";
    default:           return "";
    }
}

/* fade is the odd one out: the kernel accepts 0..9 only, with 0 as neutral,
 * while the other four are -9..+9 offsets. Reporting this lets the renderer
 * avoid implying a negative half the field does not have. */
int look_field_one_way(int field) {
    return field == F_FADE;
}

unsigned look_menu_drag(struct look_menu *m, int x, int y) {
    (void)y;
    if (!m->visible || !m->dragging) return 0;
    if (m->mode == MODE_ADJUST) {
        int v = look_menu_adjust_at(x);
        if (v == m->adj[m->field]) return 0;
        m->adj[m->field] = v;
        return LOOK_ADJUSTED | LOOK_REDRAW;
    }
    int s = look_menu_strength_at(x);
    if (s == m->strength) return 0;
    m->strength = s;
    return LOOK_ADJUSTED | LOOK_REDRAW;
}

unsigned look_menu_touch(struct look_menu *m, int down, int x, int y) {
    if (!m->visible) return 0;
    if (!down) {
        int btn = m->btn, row = m->selected;
        m->touching = 0;
        m->btn = 0;
        m->dragging = 0;
        m->selected = -1;
        if (btn == 1) {                     /* 上一页 / 上一项 */
            if (m->mode == MODE_ADJUST) {
                if (m->field > 0) m->field--;
            } else if (m->page > 0) {
                m->page--;
            }
            return LOOK_REDRAW;
        }
        if (btn == 2) {                     /* 下一页 / 下一项 */
            if (m->mode == MODE_ADJUST) {
                if (m->field + 1 < ADJ_COUNT) m->field++;
            } else if (m->page + 1 < look_menu_page_count()) {
                m->page++;
            }
            return LOOK_REDRAW;
        }
        if (btn == 9) {                     /* 微调: list -> adjust */
            m->mode = MODE_ADJUST;
            m->field = F_CONTRAST;
            return LOOK_REDRAW;
        }
        if (btn == 10) {                    /* 完成: adjust -> list */
            m->mode = MODE_LIST;
            return LOOK_REDRAW;
        }
        if (btn == 4) {                     /* slider release: commit now */
            m->commit = 1;
            return LOOK_APPLIED | LOOK_REDRAW;
        }
        if (btn == 5) return look_menu_close(m);    /* 关: leave the overlay */
        if (btn == 6) {                     /* 原: look off, overlay stays */
            m->sel = 0;
            return LOOK_APPLIED | LOOK_REDRAW;
        }
        if (btn == 7) {                     /* 弱 / −: one step down */
            if (m->mode == MODE_ADJUST) {
                /* fade bottoms out at 0, not -9: the kernel only accepts 0..9. */
                int lo = ADJ_MIN;
                if (look_field_one_way(m->field)) lo = 0;
                if (m->adj[m->field] <= lo) return LOOK_REDRAW;
                m->adj[m->field]--;
                m->commit = 1;
                return LOOK_ADJUSTED | LOOK_REDRAW;
            }
            if (m->strength <= STRENGTH_MIN) return LOOK_REDRAW;
            m->strength--;
            m->commit = 1;                  /* a discrete step is final, unlike a drag */
            return LOOK_ADJUSTED | LOOK_REDRAW;
        }
        if (btn == 8) {                     /* 强 / +: one step up */
            if (m->mode == MODE_ADJUST) {
                int hi = look_field_one_way(m->field) ? 9 : ADJ_MAX;
                if (m->adj[m->field] >= hi) return LOOK_REDRAW;
                m->adj[m->field]++;
                m->commit = 1;
                return LOOK_ADJUSTED | LOOK_REDRAW;
            }
            if (m->strength >= STRENGTH_MAX) return LOOK_REDRAW;
            m->strength++;
            m->commit = 1;
            return LOOK_ADJUSTED | LOOK_REDRAW;
        }
        if (row < 0) return LOOK_REDRAW;
        if (m->mode == MODE_ADJUST) {
            if (row < ADJ_COUNT) m->field = row;
            return LOOK_REDRAW;
        }
        /* One tap applies. See the note in look_menu.h for why the double-tap
         * commit was dropped. */
        return look_menu_pick(m, look_menu_top(m) + row);
    }
    /* Every press is processed. The old `touch_ready` gate swallowed the first
     * tap after opening, which cost a third tap once commits became double
     * taps. A stray press can only ARM a row, never apply one, so there is
     * nothing left to protect against. */
    m->touching = 1;

    /* The two global keys are checked before anything else.
     *
     * 关 sits top right and its y range overlaps 上一页's, so it has to win the
     * tie. 原 sits right, just above the slider bar, so the two no longer
     * overlap at all -- but it is still tested first as belt-and-braces, in
     * case someone later moves the bar up.
     * Both hot zones include the halo, so a tap just outside still lands. */
    if (x >= BTN_EXIT_X0 - BTN_KEY_GLOW - 4 && x <= BTN_EXIT_X1 + BTN_KEY_GLOW + 4 &&
        y >= BTN_EXIT_Y0 - BTN_KEY_GLOW - 2 && y <= BTN_EXIT_Y1 + BTN_KEY_GLOW + 2) {
        m->btn = 5;                     /* 关 */
        return LOOK_REDRAW;
    }
    if (x >= BTN_NATIVE_X0 - BTN_KEY_GLOW - 4 && x <= BTN_NATIVE_X1 + BTN_KEY_GLOW + 4 &&
        y >= BTN_NATIVE_Y0 - BTN_KEY_GLOW - 2 && y <= BTN_NATIVE_Y1 + BTN_KEY_GLOW + 2) {
        m->btn = 6;                     /* 原 */
        return LOOK_REDRAW;
    }

    /* Bottom card left of the slider: 微调 in list mode, 完成 in adjust mode.
     * Tested before the rows because it sits under 下一页, not over it. */
    if (y >= PAGE_CARD_Y0 && y <= PAGE_CARD_Y1 &&
        x >= PAGE_CARD_X0 - 2 && x <= PAGE_CARD_X1 + 2) {
        m->btn = (m->mode == MODE_LIST) ? 9 : 10;
        return LOOK_REDRAW;
    }

    /* Paging keys: full strip width, y decides only.
     * 下一页's band stops exactly at the bar's top edge -- the old `+2` slack
     * would have reached into the slider band and made the bottom sliver of
     * 下一页 steal slider taps. */
    if (x < STRIP_X1) {
        if (y <= BTN_PREV_Y1) {
            m->btn = 1;
            return LOOK_REDRAW;
        }
        if (y >= BTN_NEXT_Y0 && y < BTN_NEXT_Y1) {
            m->btn = 2;
            return LOOK_REDRAW;
        }
    }

    /* Strength slider, hosted by the bottom bar. The bar spans x 152..640, so
     * it is entirely to the right of the strip and can never steal a row tap
     * or a paging tap. Pressing anywhere in the band grabs the knob and jumps
     * it to that x, so a single tap works even if dragging does not. */
    /* 弱 / 强 first: they are step buttons, and their targets sit inside the
     * band the slider would otherwise claim. Testing them first means a tap on
     * the glyph steps the value instead of jumping the knob to the extreme. */
    if (y >= BAR_Y0 && y <= BAR_Y1) {
        if (x >= STEP_BTN_X0 && x < STEP_BTN_X0 + STEP_BTN_W) {
            m->btn = 7;
            return LOOK_REDRAW;
        }
        if (x > SLIDER_X1 + 8 && x <= SLIDER_X1 + 8 + STEP_BTN_W) {
            m->btn = 8;
            return LOOK_REDRAW;
        }
    }

    /* Slider band: full bar height, from just past 弱 to just past the track.
     * The target is far larger than the 18 px knob so the thumb does not have
     * to aim, and it starts right of the strip edge (152) so it cannot steal a
     * row tap. */
    if (x >= SLIDER_HIT_X0 && x <= SLIDER_X1 + 8 &&
        y >= BAR_Y0 && y <= BAR_Y1) {
        m->btn = 4;
        m->dragging = 1;
        if (m->mode == MODE_ADJUST) {
            m->adj[m->field] = look_menu_adjust_at(x);
        } else {
            m->strength = look_menu_strength_at(x);
        }
        return LOOK_ADJUSTED | LOOK_REDRAW;
    }

    int index = look_menu_index_at(look_menu_top(m), x, y);
    m->selected = index < 0 ? -1 : index - look_menu_top(m);
    return LOOK_REDRAW;
}
