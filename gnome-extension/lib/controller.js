// Unified client controller for vox2ai GNOME extension

import GLib from 'gi://GLib';
import St from 'gi://St';

import {BackendService} from './backendService.js';
import {Connection} from './connection.js';
import {State} from './state.js';

const MAX_WAVEFORM_BARS = 14;

export const Controller = class Controller {
    constructor(settings, soundFeedback = null, notifications = null) {
        this._settings = settings;
        this._sound = soundFeedback;
        this._notifications = notifications;
        this._listeners = new Set();
        this._popupHandler = null;
        this._connection = null;
        this._toastTimer = null;

        this.state = {
            status: State.DISCONNECTED,
            statusMessage: '',
            connectionState: 'disconnected',
            needsSetup: false,
            config: null,
            capabilities: {voice: true, screen: true, ocr: false},
            messages: [],          // {role: 'user'|'assistant'|'tool', text, streaming?, tool?, summary?, success?, output?}
            pendingApproval: null, // {tool, summary, command, risk, detail, blocked}
            attachedScreen: null,  // {contextId, imagePath, width, height}
            waveform: new Array(MAX_WAVEFORM_BARS).fill(0),
            speaking: false,
            error: '',
            toast: '',
        };
    }

    onUpdate(fn) {
        this._listeners.add(fn);
    }

    offUpdate(fn) {
        this._listeners.delete(fn);
    }

    setPopupHandler(handler) {
        this._popupHandler = handler;
    }

    _notify() {
        for (const fn of this._listeners) {
            try {
                fn(this.state);
            } catch (e) {
                log(`[vox2ai] listener error: ${e}`);
            }
        }
    }

    _setState(patch) {
        Object.assign(this.state, patch);
        this._notify();
    }

    _send(payload) {
        if (!this._connection)
            return false;
        return this._connection.send(payload);
    }

    // ── Backend connection ────────────────────────────────────

    async startBackend() {
        this._setState({status: State.BACKEND_STARTING, statusMessage: 'Starting backend...', error: ''});
        try {
            const active = await BackendService.isActive();
            if (!active.ok)
                await BackendService.start();
        } catch (e) {
            log(`[vox2ai] backend autostart error: ${e}`);
        }
        this.connect();
    }

    connect() {
        if (this._connection)
            this._connection.disconnect();

        const port = this._settings?.get_int('backend-port') || 8765;
        this._connection = new Connection('127.0.0.1', port);
        this._connection.onEvent((type, data) => {
            if (type === 'state')
                this._onConnectionState(data);
            else if (type === 'event')
                this._onBackendEvent(data);
        });
        this._connection.connect();
    }

    _onConnectionState(connState) {
        if (connState === 'connected') {
            this._setState({
                connectionState: 'connected',
                status: State.IDLE,
                statusMessage: '',
                error: '',
            });
            this._send({type: 'get_settings'});
        } else if (connState === 'disconnected') {
            this._setState({
                connectionState: 'disconnected',
                status: State.DISCONNECTED,
                statusMessage: 'Backend offline',
            });
        } else {
            this._setState({connectionState: connState});
        }
    }

    // ── User actions ──────────────────────────────────────────

    submitPrompt(text) {
        const cleaned = String(text || '').trim();
        if (!cleaned)
            return;

        const screen = this.state.attachedScreen;
        const messages = [...this.state.messages, {role: 'user', text: cleaned}];
        this._setState({
            messages,
            attachedScreen: null,
            error: '',
            pendingApproval: null,
        });

        this._send({
            type: 'submit_prompt',
            text: cleaned,
            screen_context_id: screen ? screen.contextId : null,
        });
    }

    startRecording() {
        this._setState({
            error: '',
            waveform: new Array(MAX_WAVEFORM_BARS).fill(0),
            speaking: false,
        });
        this._send({type: 'start_recording'});
    }

    stopRecording() {
        this._send({type: 'stop_recording'});
    }

    cancel() {
        this._send({type: 'cancel'});
        this._setState({
            status: State.IDLE,
            statusMessage: '',
            pendingApproval: null,
        });
    }

    clearConversation() {
        this._send({type: 'clear_conversation'});
        this._setState({
            messages: [],
            attachedScreen: null,
            pendingApproval: null,
            error: '',
        });
    }

    captureScreen() {
        this._setState({error: ''});
        if (this._popupHandler)
            this._popupHandler.close();
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 180, () => {
            this._send({type: 'capture_screen'});
            return false;
        });
    }

    clearAttachedScreen() {
        this._setState({attachedScreen: null});
    }

    approveTool() {
        this._setState({pendingApproval: null});
        this._send({type: 'approve_tool'});
    }

    denyTool() {
        this._setState({pendingApproval: null});
        this._send({type: 'deny_tool'});
    }

    runCommandDirect(command) {
        const cmd = String(command || '').trim();
        if (!cmd)
            return;
        this._send({type: 'run_command_direct', command: cmd});
    }

    explainCommand(command) {
        const cmd = String(command || '').trim();
        if (!cmd)
            return;
        this.submitPrompt(`Explain this shell command briefly:\n\`\`\`bash\n${cmd}\n\`\`\``);
    }

    saveQuickSetup({provider, model, apiKey, baseUrl = ''}) {
        const llm = {provider, model};
        if (apiKey)
            llm.api_key = apiKey;
        if (baseUrl)
            llm.base_url = baseUrl;
        this._send({type: 'update_settings', patch: {llm}});
    }

    copyText(text, feedback = 'Copied') {
        try {
            St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, String(text || ''));
            this.showToast(feedback);
        } catch (e) {
            log(`[vox2ai] clipboard error: ${e}`);
        }
    }

    showToast(message) {
        if (this._toastTimer) {
            GLib.source_remove(this._toastTimer);
            this._toastTimer = null;
        }
        this._setState({toast: String(message || '')});
        if (message) {
            this._toastTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1800, () => {
                this._toastTimer = null;
                this._setState({toast: ''});
                return false;
            });
        }
    }

    // ── Backend event handling ────────────────────────────────

    _onBackendEvent(event) {
        if (!event || typeof event.type !== 'string')
            return;

        switch (event.type) {
        case 'state':
            this._handleStateEvent(event);
            break;

        case 'audio_level': {
            const bars = this.state.waveform.slice(1);
            const norm = Math.min(1, Math.max(0, (event.rms || 0) * 14));
            bars.push(norm);
            this._setState({waveform: bars, speaking: !!event.speaking});
            break;
        }

        case 'transcript': {
            const text = String(event.text || '').trim();
            if (text) {
                const messages = [...this.state.messages, {role: 'user', text}];
                this._setState({messages});
            }
            break;
        }

        case 'tool_started': {
            const messages = [
                ...this.state.messages,
                {
                    role: 'tool',
                    tool: event.tool,
                    summary: event.summary || event.tool,
                    running: true,
                    success: true,
                    output: '',
                },
            ];
            this._setState({messages});
            break;
        }

        case 'tool_finished': {
            const messages = [...this.state.messages];
            let updated = false;
            for (let i = messages.length - 1; i >= 0; i--) {
                if (messages[i].role === 'tool' && messages[i].running && messages[i].tool === event.tool) {
                    messages[i] = {
                        ...messages[i],
                        running: false,
                        success: !!event.success,
                        summary: event.summary || messages[i].summary,
                        output: event.output || '',
                    };
                    updated = true;
                    break;
                }
            }
            if (!updated) {
                messages.push({
                    role: 'tool',
                    tool: event.tool,
                    summary: event.summary || event.tool,
                    running: false,
                    success: !!event.success,
                    output: event.output || '',
                });
            }
            this._setState({messages});
            break;
        }

        case 'tool_approval_required':
            this._setState({
                pendingApproval: {
                    tool: event.tool,
                    summary: event.summary || event.command,
                    command: event.command || '',
                    risk: event.risk || 'medium',
                    detail: event.detail || '',
                    blocked: !!event.blocked,
                },
            });
            if (this._popupHandler)
                this._popupHandler.open();
            break;

        case 'answer_start': {
            const messages = [...this.state.messages, {role: 'assistant', text: '', streaming: true}];
            this._setState({messages, pendingApproval: null});
            break;
        }

        case 'answer_delta': {
            const messages = [...this.state.messages];
            const last = messages[messages.length - 1];
            if (last && last.role === 'assistant' && last.streaming) {
                messages[messages.length - 1] = {
                    ...last,
                    text: `${last.text}${event.delta || ''}`,
                };
                this._setState({messages});
            }
            break;
        }

        case 'answer_done': {
            const messages = [...this.state.messages];
            const last = messages[messages.length - 1];
            const finalText = String(event.text || '');
            if (last && last.role === 'assistant') {
                messages[messages.length - 1] = {role: 'assistant', text: finalText, streaming: false};
            } else if (finalText) {
                messages.push({role: 'assistant', text: finalText, streaming: false});
            }
            this._setState({messages, pendingApproval: null});
            this._notifications?.notify('vox2ai', finalText.slice(0, 120));
            break;
        }

        case 'screen_ready':
            this._setState({
                attachedScreen: {
                    contextId: event.context_id,
                    imagePath: event.image_path,
                    width: event.width || 0,
                    height: event.height || 0,
                },
            });
            if (this._popupHandler) {
                this._popupHandler.open();
                this._popupHandler.focusInput();
            }
            break;

        case 'conversation_cleared':
            this._setState({messages: [], pendingApproval: null, attachedScreen: null});
            break;

        case 'settings':
            this._setState({
                config: event.config || null,
                needsSetup: !!(event.config && event.config.needs_setup),
                capabilities: event.capabilities || this.state.capabilities,
            });
            break;

        case 'error':
            this._sound?.playError();
            this._setState({error: String(event.message || 'Unknown error'), pendingApproval: null});
            break;
        }
    }

    _handleStateEvent(event) {
        const prev = this.state.status;
        const next = event.state || State.IDLE;
        if (next === State.LISTENING && prev !== State.LISTENING)
            this._sound?.playRecordingStarted();
        else if (prev === State.LISTENING && next !== State.LISTENING)
            this._sound?.playRecordingStopped();

        const patch = {
            status: next,
            statusMessage: event.message || '',
        };
        if (next === State.IDLE)
            patch.pendingApproval = null;
        this._setState(patch);
    }

    destroy() {
        if (this._toastTimer) {
            GLib.source_remove(this._toastTimer);
            this._toastTimer = null;
        }
        if (this._connection) {
            this._connection.disconnect();
            this._connection = null;
        }
        this._listeners.clear();
    }
};
