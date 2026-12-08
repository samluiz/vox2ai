// Lightweight desktop notifications when popup is closed

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export const Notifications = class Notifications {
    constructor(isPopupOpen) {
        this._isPopupOpen = isPopupOpen || (() => false);
    }

    notify(title, body = '') {
        try {
            if (this._isPopupOpen())
                return;
            Main.notify(title, body || '');
        } catch (e) {
            log(`[vox2ai] notification error: ${e}`);
        }
    }
};
