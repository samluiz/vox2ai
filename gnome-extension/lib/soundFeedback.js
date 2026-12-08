// Subtle OS-native sound feedback (non-fatal if unavailable)

export const SoundFeedback = class SoundFeedback {
    constructor(settings) {
        this._settings = settings;
    }

    playRecordingStarted() {
        this._play('message-new-instant');
    }

    playRecordingStopped() {
        this._play('complete');
    }

    playError() {
        this._play('dialog-warning');
    }

    _enabled() {
        try {
            return this._settings?.get_boolean('sound-feedback') ?? true;
        } catch (_e) {
            return false;
        }
    }

    _play(themeName) {
        if (!this._enabled())
            return;
        try {
            const player = global.display?.get_sound_player?.();
            if (player)
                player.play_from_theme(themeName, 'vox2ai', null);
        } catch (e) {
            log(`[vox2ai] sound feedback unavailable: ${e}`);
        }
    }
};
