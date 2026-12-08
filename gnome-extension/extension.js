// vox2ai GNOME Shell Extension — simple, plug-and-play desktop agent

import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Controller} from './lib/controller.js';
import {Notifications} from './lib/notifications.js';
import {SoundFeedback} from './lib/soundFeedback.js';
import {PanelIndicator} from './lib/ui/panelIndicator.js';
import {State} from './lib/state.js';

export default class Vox2aiExtension extends Extension {
    constructor(...args) {
        super(...args);
        this._settings = null;
        this._controller = null;
        this._indicator = null;
        this._keybindingActive = false;
        this._shortcutSignalId = null;
    }

    enable() {
        try {
            this._settings = this.getSettings();
            const sound = new SoundFeedback(this._settings);
            const notifications = new Notifications(
                () => !!(this._indicator && this._indicator.menu.isOpen),
            );

            this._controller = new Controller(this._settings, sound, notifications);
            this._indicator = new PanelIndicator(this._controller);
            Main.panel.addToStatusArea('vox2ai', this._indicator, 1, 'right');

            this._controller.startBackend();
            this._syncKeybinding();

            this._shortcutSignalId = this._settings.connect(
                'changed::shortcut-enabled',
                () => this._syncKeybinding(),
            );
        } catch (e) {
            log(`[vox2ai] enable error: ${e}\n${e.stack || ''}`);
        }
    }

    _syncKeybinding() {
        const enabled = this._settings?.get_boolean('shortcut-enabled') ?? true;
        if (enabled && !this._keybindingActive) {
            try {
                Main.wm.addKeybinding(
                    'activate-shortcut',
                    this._settings,
                    Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                    Shell.ActionMode.ALL,
                    () => this._onActivateShortcut(),
                );
                this._keybindingActive = true;
            } catch (e) {
                log(`[vox2ai] keybinding registration failed: ${e}`);
            }
        } else if (!enabled && this._keybindingActive) {
            try {
                Main.wm.removeKeybinding('activate-shortcut');
            } catch (_e) {}
            this._keybindingActive = false;
        }
    }

    _onActivateShortcut() {
        if (!this._controller || !this._indicator)
            return;

        const status = this._controller.state.status;
        if (status === State.LISTENING) {
            this._controller.stopRecording();
            return;
        }

        if (!this._indicator.menu.isOpen) {
            this._indicator.skipNextFocus();
            this._indicator.menu.open();
        }

        if (status === State.IDLE && !this._controller.state.needsSetup)
            this._controller.startRecording();
        else
            this._indicator._assistantItem?.focusInput();
    }

    disable() {
        if (this._shortcutSignalId && this._settings) {
            this._settings.disconnect(this._shortcutSignalId);
            this._shortcutSignalId = null;
        }
        if (this._keybindingActive) {
            try {
                Main.wm.removeKeybinding('activate-shortcut');
            } catch (_e) {}
            this._keybindingActive = false;
        }
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
        if (this._controller) {
            this._controller.destroy();
            this._controller = null;
        }
        this._settings = null;
    }
}
