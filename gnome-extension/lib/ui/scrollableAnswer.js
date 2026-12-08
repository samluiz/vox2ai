// ponytail: St.ScrollView manages the viewport automatically on GNOME 50.
// No manual St.Viewport — set_child() on the ScrollView directly.
import GLib from 'gi://GLib';
import St from 'gi://St';

export class ScrollableAnswerArea {
    constructor() {
        this._content = new St.BoxLayout({
            vertical: true,
            x_expand: true,
            y_expand: false,
            style_class: 'vox2ai-answer-content',
        });

        this._scrollView = new St.ScrollView({
            style_class: 'vox2ai-answer-scroll',
            overlay_scrollbars: false,
            x_expand: true,
            y_expand: true,
        });
        this._scrollView.set_policy(St.PolicyType.NEVER, St.PolicyType.AUTOMATIC);
        this._scrollView.set_child(this._content);
        this._scrollTimers = [];
        this._destroyed = false;
        this._scrollView.connect('destroy', () => this._clearScrollTimers());
    }

    get actor() {
        return this._scrollView;
    }

    get content() {
        return this._content;
    }

    setContent(actor) {
        this.clear();
        if (actor)
            this._content.add_child(actor);
    }

    clear() {
        this._content.destroy_all_children();
    }

    scrollToBottom() {
        this._scheduleScroll(GLib.idle_add, GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._scrollToBottomNow();
        });
        // The allocation can settle after the first idle callback on Shell.
        this._scheduleScroll(GLib.timeout_add, GLib.PRIORITY_DEFAULT, () => {
            this._scrollToBottomNow();
        }, 24);
    }

    isAtBottom(threshold = 4) {
        try {
            const adjustment = this._scrollView.get_vscroll_bar()?.get_adjustment();
            if (!adjustment)
                return true;
            return adjustment.get_value() + adjustment.get_page_size() >=
                adjustment.get_upper() - threshold;
        } catch (e) {
            return true;
        }
    }

    _scheduleScroll(addSource, priority, callback, delay = null) {
        let sourceId = 0;
        const run = () => {
            this._scrollTimers = this._scrollTimers.filter(id => id !== sourceId);
            if (!this._destroyed)
                callback();
            return false;
        };
        sourceId = delay === null
            ? addSource(priority, run)
            : addSource(priority, delay, run);
        this._scrollTimers.push(sourceId);
    }

    _scrollToBottomNow() {
        try {
            const adjustment = this._scrollView.get_vscroll_bar()?.get_adjustment();
            if (!adjustment)
                return;
            adjustment.set_value(Math.max(0, adjustment.get_upper() - adjustment.get_page_size()));
        } catch (e) {
            logError(e, '[vox2ai] scroll error');
        }
    }

    _clearScrollTimers() {
        this._destroyed = true;
        for (const sourceId of this._scrollTimers) {
            try {
                GLib.source_remove(sourceId);
            } catch (e) {
                // The callback may already have run.
            }
        }
        this._scrollTimers = [];
    }

    destroy() {
        this._clearScrollTimers();
        try {
            this._scrollView.destroy();
        } catch (e) {
            logError(e, '[vox2ai] scrollable destroy error');
        }
    }
}
