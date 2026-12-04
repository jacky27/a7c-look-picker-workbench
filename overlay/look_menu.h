#ifndef A7C_LOOK_MENU_H
#define A7C_LOOK_MENU_H

/* Pure control/state logic for the on-camera look picker. No camera symbols.
 *
 * Layout (640x480), current:
 *
 *   +-- 152 px ----------+-------------------------------+
 *   | [ 上一页 ] 6..72    | ( 原 )               ( 关 )     |
 *   |  row 0   74..132    |                               |
 *   |  row 1  133..191    |        (live view,            |
 *   |  row 2  192..250    |         untouched)            |
 *   |  row 3  251..309    |                               |
 *   |  row 4  310..368    |                               |
 *   | [ 下一页 ] 369..435 |                               |
 *   | [ 1/4 ]  436..480   |  弱 ====O==== 强   (bar)      |
 *   +---------------------+-------------------------------+
 *
 * History, so the comments below make sense:
 *   v2.0  paging keys stacked under the list, standalone "关闭 Look" row,
 *         strength slider was a right-aligned capsule
 *   v3.x  keys sandwich the list; 原 (slot 0) and 关 (leave) are two separate
 *         corner keys; the slider owns a full-width bottom bar; the page
 *         readout sits in its own card under 下一页
 */

#define LOOK_COUNT 18
#define LOOK_VISIBLE 5          /* rows per page; 18 looks -> 4 pages (5/5/5/3) */

#define STRIP_X0 0
#define STRIP_X1 152

/* Bottom slider bar. Declared first because the paging key below is anchored
 * to its top edge: 下一页's bottom must line up with the bar's top, no gap.
 *
 * The bar is the same slab v2.0 used for the hint text ("点选项目 / 选中即生效 /
 * 半按快门激活预览"); the hints are gone and the slider owns the bar, with the
 * page readout pushed into its left end. */
#define BAR_X0 152            /* flush with the strip's right edge */
#define BAR_X1 640
#define BAR_Y0 436
#define BAR_Y1 480
#define SLIDER_TRACK_Y 458    /* visual track centre; the page readout aligns to it */

/* Page readout sits in the strip column, directly below 下一页 -- i.e. in the
 * band y 436..480 that the bar leaves free to the left of BAR_X0. Vertically it
 * is centred on the slider track, so it lines up with the bar to its right
 * instead of floating. Keeping it inside the strip leaves the whole bar free
 * for the slider.
 *
 * Once the paging keys grew to full row size there was no room left in the
 * strip column, so the readout moved back into the bar's left end.
 */
#define PAGE_LABEL_W 56
/* The card is no longer one width: 微调 mode uses its full extent for 完成,
 * 列表 mode splits it into page readout + 微调 key. Centring on the FULL card
 * therefore put "1/4" at 48..104 while its half ends at 72 -- the text spilled
 * 32 px across the divider and sat on top of 微调 (client screenshot).
 * Each mode now centres inside the half it actually occupies. */
#define PAGE_LABEL_X_FULL ((PAGE_CARD_X0 + PAGE_CARD_X1 - PAGE_LABEL_W) / 2)
#define PAGE_CARD_MID 76      /* left edge of the 微调 key in 列表 mode */
/* Single line on purpose: the layout checker reads simple `#define NAME value`
 * lines, and a backslash continuation is invisible to it. */
#define PAGE_LABEL_X_HALF (PAGE_CARD_X0 + (PAGE_CARD_MID - 4 - PAGE_CARD_X0 - PAGE_LABEL_W) / 2)
#define PAGE_LABEL_X PAGE_LABEL_X_HALF   /* kept for the existing call sites */
#define PAGE_LABEL_Y (SLIDER_TRACK_Y - 11)             /* lines up with the bar */

/* The bar reads:  弱 ====O====  强
 * No percentage text: the lit segments already show the value, and a second
 * numeric readout of the same number was just noise. The track runs the full
 * usable width between the two end labels. */
#define WEAK_LABEL_X 168      /* left end of the bar */
#define WEAK_LABEL_W 28

/* 弱 and 强 are BUTTONS, not decoration: each tap steps the strength one.
 *
 * This is the safety net for "can the knob actually be dragged". If the panel
 * never updates coordinates while a finger is held down, dragging is impossible
 * on this body -- but these two still let the user reach every value with
 * repeated taps. That is the difference between "less convenient" and "broken".
 *
 * The targets are deliberately larger than the glyphs (they include the halo
 * area) and take priority over the slider hit test, so a tap on 弱 can never be
 * swallowed as "grab the knob at the far left". */
#define STEP_BTN_X0 156       /* left edge of the 弱 target */
#define STEP_BTN_W 44         /* wide enough for a thumb, centred on the glyph */
#define SLIDER_HIT_X0 (WEAK_LABEL_X + STEP_BTN_W)   /* slider starts past 弱 */
/* 强 is pinned to a fixed x, NOT derived from SLIDER_X1: deriving it made the
 * gap between the knob and the glyph constant at 7 px no matter where the track
 * ended, so shortening the track moved the label too and fixed nothing. */
#define STRONG_LABEL_X 596
#define STRONG_LABEL_W 28
#define SLIDER_X0 206         /* track start, after 弱 */
/* Track end pulled back to 566: at full strength the knob's right edge is 575
 * and 强's glyph starts at 594+16=610, so there is a visible gap instead of the
 * 7 px sliver that made them look welded together. */
#define SLIDER_X1 566
#define SLIDER_Y0 438         /* hit band top */
#define SLIDER_Y1 478         /* hit band bottom */
#define SLIDER_SEGS 10        /* one segment per strength step */

/* The knob is a SQUARE rounded block, i.e. the same shape family as the
 * segments rather than the tall pill it used to be. Same width as height, so it
 * reads as a piece of the track that you grabbed instead of a slider thumb.
 *
 * KNOB_HIT_PAD is how far outside the track a press still counts as grabbing
 * it. The visual is 18 px; the target is 18 + 2*44 = 106 px across, which is
 * what the red circle in the brief sketched. Touch targets on a camera are
 * driven by the thumb, not by the artwork. */
#define KNOB_SIZE 18
#define KNOB_HIT_PAD 44
#define SLIDER_SEG_GAP 2
#define STRENGTH_MIN 1
#define STRENGTH_MAX 10
#define STRENGTH_DEFAULT 10

/* Row pitch 59 and paging keys 67. The list gap is 295 px (上一页 ends 72,
 * 下一页 starts 369) and 295 / 5 = 59 exactly, so nothing is squeezed and no
 * band is left over. The paging keys are deliberately taller than a row -- they
 * are the two most-tapped controls and a bigger target is worth the 8 px.
 * The 1 px seam is still hit-tested as part of its row, so there is no dead
 * band anywhere in the column. */
#define STRIP_ROW_H 59
#define BTN_PAGE_H 67           /* paging keys are taller than a row, easier to hit */
#define STRIP_ROW_X0 4          /* row panel left edge */
#define STRIP_ROW_X1 148        /* row panel right edge */
#define STRIP_ACCENT_W 4        /* orange marker on the current row */

/* Paging keys: taller than a look row, so they are just as easy to hit.
 * 上一页 is back at the top of the strip (原 no longer occupies that corner);
 * 下一页 is anchored to the screen bottom and overlaps the bar's y band, but
 * only in x 0..152 where the bar does not paint.
 * Hit testing is y-only inside the strip, no x aiming required. */
#define BTN_PREV_Y0 6
#define BTN_PREV_Y1 (BTN_PREV_Y0 + BTN_PAGE_H)
/* 下一页's BOTTOM sits exactly on the bar's top edge; the band below it
 * (y 436..480, x 0..152) is the page readout card. */
#define BTN_NEXT_Y1 BAR_Y0
#define BTN_NEXT_Y0 (BTN_NEXT_Y1 - BTN_PAGE_H)

/* The rows fill the gap between the two keys exactly: 295 px / 5 = 59. */
#define STRIP_Y0 (BTN_PREV_Y1 + 1)
#define STRIP_STEP STRIP_ROW_H
#define STRIP_CELL_H (STRIP_ROW_H - 1)

/* Page readout card: the strip's width, the bar's height, sitting directly
 * under 下一页 and separated from the slider by the bar's left edge at 152. */
#define PAGE_CARD_X0 4
#define PAGE_CARD_X1 (STRIP_X1 - 4)
/* 3 px below the bar's top, not flush with it. 下一页's own frame ends at 436
 * and the card's frame used to start at 435 -- they overlapped, and since both
 * use the same fill AND the same rule colour the two blocks fused into one
 * shape: "1/4" read as part of the 下一页 key. Starting at 439 leaves row 437
 * unpainted, so the live view shows through and the two read as separate. */
#define PAGE_CARD_Y0 (BAR_Y0 + 3)
#define PAGE_CARD_Y1 BAR_Y1


/* Two separate keys. They do different things and used to be one ambiguous X:
 *   关  = leave the overlay, back to the native camera UI     (top right)
 *   原  = look off (slot 0), the overlay stays open           (top left)
 * They live in opposite top corners on purpose: they are the destructive/global
 * pair and must never be confused with the per-row taps in the left strip.
 * 原 used to sit on the right, over the live view; moving it to the top left
 * keeps the whole right half of the screen completely unpainted.
 *
 * Drawn as a soft multi-layer button: a low-alpha halo behind a solid core, so
 * the edge reads as rounded instead of a hard rectangle. GEN_Panel has no
 * corner radius, and pulling in GEN_CacheInsImg (bitmap blit) for a 56x52 key
 * is not worth the ABI risk. */
#define BTN_KEY_W 56
#define BTN_KEY_H 52
#define BTN_EXIT_X0 566
#define BTN_EXIT_X1 (BTN_EXIT_X0 + BTN_KEY_W)
#define BTN_KEY_TOP 14        /* inset from the screen edge, not flush */
#define BTN_EXIT_Y0 BTN_KEY_TOP
#define BTN_EXIT_Y1 (BTN_EXIT_Y0 + BTN_KEY_H)

/* 原 sits at the top-left of the PICTURE, i.e. just right of the strip, not
 * stacked above the look list. Keeping it out of the strip column means the
 * column is list + paging keys only, and 上一页 can go back to the very top. */
#define BTN_NATIVE_X0 (STRIP_X1 + 16)
#define BTN_NATIVE_X1 (BTN_NATIVE_X0 + BTN_KEY_W)
#define BTN_NATIVE_Y0 BTN_KEY_TOP
#define BTN_NATIVE_Y1 (BTN_NATIVE_Y0 + BTN_KEY_H)

#define BTN_KEY_GLOW 5        /* halo overhang on each side */


/* One tap applies a look. A double-tap commit was tried and dropped: on a
 * resistive panel it needs a repeat you cannot make reliably while the same
 * thumb is working the shutter, and when the window is missed the row just
 * lights up and nothing happens -- which reads as a broken button.
 *
 * The accidental-change risk is now covered differently: 弱 / 强 are their own
 * -/+ buttons, so the strength can always be nudged one step at a time even if
 * dragging turns out not to work on this panel. */

/* The five imaging fields the kernel accepts besides strength. Ranges are not
 * guesses -- they come from disassembling zvc_adjust_valid (see
 * tools/check_kernel_facts.py):
 *   contrast / saturation / highlight / shadow  -9..+9, packed as value + 9
 *   fade                                         0..9, packed raw
 *   strength                                     1..10, packed raw
 * Bits 28..31 belong to no field and must stay zero. */
#define ADJ_COUNT 5
#define ADJ_MIN (-9)
#define ADJ_MAX 9
#define ADJ_NEUTRAL 0

enum look_field {
    F_CONTRAST = 0,
    F_SATURATION = 1,
    F_HIGHLIGHT = 2,
    F_SHADOW = 3,
    F_FADE = 4
};

/* Two screens share one set of widgets. The look list, the five-row window,
 * the slider, the paging keys and the bottom card are all reused -- nothing is
 * allocated per screen. */
enum look_mode {
    MODE_LIST = 0,                /* 5 rows = looks, slider = strength */
    MODE_ADJUST = 1               /* 5 rows = imaging fields, slider = the field */
};

struct look_menu {
    int visible, page;
    int mode;                     /* MODE_LIST / MODE_ADJUST */
    int field;                    /* MODE_ADJUST: which row is being edited */
    int adj[ADJ_COUNT];           /* 5 imaging values, indexed by look_field */
    int sel;                      /* 0 = look off, 1..18 = kernel slot */
    int last;                     /* last non-zero sel */
    int selected;                 /* row highlighted under the finger, -1 none */
    int touching;                 /* diagnostics only: mirrored into the touch trace.
                                   * Not a gesture state -- the list never scrolls. */
    int btn;                      /* 0 none, 1 prev, 2 next, 4 slider,
                                   * 5 离开 (exit overlay), 6 原色 (look off),
                                   * 7 弱/- (-1 step), 8 强/+ (+1 step),
                                   * 9 微调 (enter adjust), 10 完成 (leave adjust) */
    int strength;                 /* 1..10, packed into bits 24..27 */
    int dragging;                 /* slider is being held down */
    int commit;                   /* set once when the slider is released */
    unsigned last_sample, hold_started;
    int have_sample, released, pending, fired;
};

enum look_change {
    LOOK_REDRAW = 1,
    LOOK_OPENED = 2,
    LOOK_CLOSED = 4,
    LOOK_APPLIED = 8,
    LOOK_ADJUSTED = 16
};

void look_menu_init(struct look_menu *m);
const char *look_name(int index);      /* index 0..17 -> display name */
unsigned look_menu_hold(struct look_menu *m, unsigned now_ms, int pressed);
int look_menu_top(const struct look_menu *m);
int look_menu_page_count(void);
int look_menu_index_at(int top, int x, int y);
unsigned look_menu_pick(struct look_menu *m, int index);
unsigned look_menu_touch(struct look_menu *m, int down, int x, int y);
unsigned look_menu_drag(struct look_menu *m, int x, int y);
unsigned look_menu_close(struct look_menu *m);
int look_menu_strength_at(int x);
/* MODE_ADJUST: map an x on the track to the value of the field being edited.
 * The track represents ADJ_MIN..ADJ_MAX (19 values), so this is a continuous
 * mapping rather than the 10 discrete steps strength uses. */
int look_menu_adjust_at(int x);
/* 0..4 -> the field's display name. */
const char *look_field_name(int field);
/* True when the field only accepts positive values (fade), so the renderer can
 * draw a one-sided track instead of implying a negative half. */
int look_field_one_way(int field);

#endif
