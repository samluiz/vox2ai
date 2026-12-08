// Panel indicator for vox2ai — opens assistant popover on click

import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

import {AssistantWidget} from './assistantWidget.js';
import {State} from '../state.js';

export const PanelIndicator = class PanelIndicator extends PanelMenu.Button {
    static { GObject.registerClass(this); }

    _init(controller) {
        super._init(0.0, 'vox2ai', false);
        this._controller = controller;
        this._skipNextFocus = false;

        this._dot = new St.Icon({
            icon_name: 'media-record-symbolic',
            style_class: 'system-status-icon vox2ai-panel-icon vox2ai-panel-icon-idle',
            icon_size: 16,
        });
        this.add_child(this._dot);

        this._assistantItem = new AssistantWidget(
            controller,
            () => this._openPrefs(),
            () => this.menu.close(),
        );
        this.menu.addMenuItem(this._assistantItem);

        this._menuOpenId = this.menu.connect('open-state-changed', (_menu, open) => {
            if (open) {
                if (this._skipNextFocus) {
                    this._skipNextFocus = false;
                    return;
                }
                if (this._controller.state.status === State.IDLE)
                    this._assistantItem.focusInput();
            }
        });

        this._onControllerUpdate = (state) => this._syncDot(state);
        controller.onUpdate(this._onControllerUpdate);
        this._syncDot(controller.state);

        this._controller.setPopupHandler({
            open: () => this.menu.open(),
            close: () => this.menu.close(),
            focusInput: () => this._assistantItem.focusInput(),
        });
    }

    skipNextFocus() {
        this._skipNextFocus = true;
    }

    _syncDot(state) {
        const s = state.status;
        if (s === State.LISTENING)
            this._dot.style_class = 'system-status-icon vox2ai-panel-icon vox2ai-panel-icon-recording';
        else if (s === State.ERROR || s === State.DISCONNECTED)
            this._dot.style_class = 'system-status-icon vox2ai-panel-icon vox2ai-panel-icon-error';
        else if (s === State.BACKEND_STARTING || s === State.THINKING || s === State.APPROVAL_REQUIRED)
            this._dot.style_class = 'system-status-icon vox2ai-panel-icon vox2ai-panel-icon-pending';
        else
            this._dot.style_class = 'system-status-icon vox2ai-panel-icon vox2ai-panel-icon-idle';
    }

    _openPrefs() {
        try {
            GLib.spawn_command_line_async('gnome-extensions prefs vox2ai@samluiz.com');
        } catch (e) {
            log(`[vox2ai] prefs error: ${e}`);
        }
    }

    destroy() {
        if (this._menuOpenId) {
            this.menu.disconnect(this._menuOpenId);
            this._menuOpenId = null;
        }
        if (this._assistantItem) {
            this._assistantItem.destroy();
            this._assistantItem = null;
        }
        if (this._controller && this._onControllerUpdate) {
            this._controller.offUpdate(this._onControllerUpdate);
            this._onControllerUpdate = null;
        }
        super.destroy();
    }
};
