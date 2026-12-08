// Minimal state enum for vox2ai GNOME extension

export const State = Object.freeze({
    DISCONNECTED: 'disconnected',
    BACKEND_STARTING: 'backend-starting',
    IDLE: 'idle',
    LISTENING: 'listening',
    TRANSCRIBING: 'transcribing',
    THINKING: 'thinking',
    ANSWERING: 'answering',
    APPROVAL_REQUIRED: 'approval_required',
    ERROR: 'error',
});
