const mic = $('mic');
const speechStatus = $('speechStatus');
const player = new Audio();
let recording, stopTimer, voiceSession = 0;
const readAloud = $('readAloud');
readAloud.checked = sessionStorage.getItem('localSpeech') !== 'off';
const speaker = $('speaker');
speaker.value = localStorage.getItem('tutorSpeaker') === 'aidar' ? 'aidar' : 'eugene';
speaker.onchange = () => {
  localStorage.setItem('tutorSpeaker', speaker.value);
  cancelVoice();
};

function micLabel(active) {
  const title = active ? 'Остановить и отправить' : 'Говорить';
  mic.title = title;
  mic.setAttribute('aria-label', title);
  mic.setAttribute('aria-pressed', String(active));
  mic.querySelector('span').textContent = active ? 'Отправить' : title;
  mic.classList.toggle('recording', active);
  $('voiceStage').classList.toggle('listening', active);
}

function stopAudio() {
  player.pause();
  player.remove();
  if (player.src) URL.revokeObjectURL(player.src);
  player.removeAttribute('src');
  $('voiceStage').classList.remove('speaking');
  $('silence').hidden = true;
  speechStatus.textContent = '';
}

function displayQuestion(text) {
  const heard = $('heard');
  heard.textContent = text;
  heard.scrollTop = heard.scrollHeight;
}

function cancelVoice() {
  if (recording || $('question').readOnly) displayQuestion('');
  voiceSession++;
  clearTimeout(stopTimer);
  if (recording?.state === 'recording') recording.stop();
  recording = null;
  $('question').readOnly = false;
  mic.disabled = $('send').disabled = $('question').disabled;
  micLabel(false);
  stopAudio();
}

async function speakAnswer(text) {
  cancelVoice();
  const session = voiceSession;
  $('silence').hidden = false;
  speechStatus.textContent = 'Готовлю озвучку…';
  try {
    const audio = await api('/voice/speak', { text, speaker: speaker.value });
    if (session !== voiceSession) return;
    player.src = URL.createObjectURL(audio);
    player.onended = stopAudio;
    await player.play();
    if (session === voiceSession) {
      speechStatus.textContent = 'Говорит ' + speaker.selectedOptions[0].textContent;
      $('voiceStage').classList.add('speaking');
    }
  } catch (error) {
    if (session !== voiceSession) return;
    if (error.message.startsWith('Сервер запущен')) {
      stopAudio();
      showError(error.message);
      return;
    }
    if (error.name === 'NotAllowedError' && player.src) {
      player.controls = true;
      player.style.maxWidth = '100%';
      speechStatus.textContent = 'Нажмите ▶ для воспроизведения';
      speechStatus.after(player);
      return;
    }
    stopAudio();
    showError(error.message);
    if ($('heard').textContent) openPanel(true);
  }
}

function setSpeech(enabled) {
  readAloud.checked = enabled;
  sessionStorage.setItem('localSpeech', enabled ? 'on' : 'off');
  if (!enabled) cancelVoice();
}

readAloud.onchange = () => setSpeech(readAloud.checked);
$('silence').onclick = cancelVoice;
window.addEventListener('pagehide', cancelVoice);
window.addEventListener('keydown', event => { if (event.key === 'Escape') cancelVoice(); });
micLabel(false);
if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
  mic.hidden = true;
  $('guidance').title = 'Запись недоступна. Используйте localhost или HTTPS.';
}

$('previewVoice').onclick = () => speakAnswer('Приветствую! Как я могу вам помочь?');

async function listMics(activeId) {
  const inputs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audioinput');
  if (!inputs.length) return;
  $('device').replaceChildren(...inputs.map((d, i) => new Option(d.label || 'Микрофон ' + (i + 1), d.deviceId)));
  if (inputs.some(d => d.deviceId === activeId)) $('device').value = activeId;
  $('micPanel').hidden = false;
}

function monitor(stream) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(stream).connect(analyser);
  context.resume().catch(() => {});
  const samples = new Float32Array(analyser.fftSize);
  let frame;
  function tick() {
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const value of samples) sum += value * value;
    $('level').value = Math.min(1, Math.sqrt(sum / samples.length) * 12);
    frame = requestAnimationFrame(tick);
  }
  tick();
  return () => {
    cancelAnimationFrame(frame);
    $('level').value = 0;
    context.close();
  };
}

$('device').onchange = () => {
  cancelVoice();
  speechStatus.textContent = 'Микрофон выбран. Нажмите «Говорить».';
};

mic.onclick = async () => {
  if (recording) {
    if (recording.state === 'recording') recording.stop();
    return;
  }
  if ($('question').value.trim()) {
    openPanel(true);
    return showError('Отправьте или очистите набранный вопрос.');
  }
  cancelVoice();
  displayQuestion('');
  const session = voiceSession;
  let stream, stopMonitor;
  mic.disabled = true;
  try {
    const deviceId = $('device').value;
    stream = await navigator.mediaDevices.getUserMedia({ audio: {
      deviceId: deviceId ? { ideal: deviceId } : undefined,
      echoCancellation: true, autoGainControl: true, channelCount: 1
    } });
    if (session !== voiceSession) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    const track = stream.getAudioTracks()[0];
    listMics(track.getSettings().deviceId).catch(() => {});
    const recorder = new MediaRecorder(stream);
    if (window.AudioContext) stopMonitor = monitor(stream);
    const parts = [];
    const project = state.project.id;
    recorder.ondataavailable = event => {
      if (event.data.size) parts.push(event.data);
    };
    recorder.onstop = async () => {
      stopMonitor?.();
      stream.getTracks().forEach(track => track.stop());
      if (session !== voiceSession) return;
      clearTimeout(stopTimer);
      recording = null;
      micLabel(false);
      mic.disabled = true;
      speechStatus.textContent = 'Распознаю вопрос…';
      try {
        if (!parts.some(part => part.size)) throw new Error('Пустая запись. Выберите другой микрофон.');
        const form = new FormData();
        form.append('file', new Blob(parts, { type: recorder.mimeType }), 'question.audio');
        const result = await api('/voice/transcribe?project_id=' + project, form);
        if (session !== voiceSession) return;
        $('question').readOnly = false;
        $('send').disabled = false;
        displayQuestion(result.text);
        $('question').value = result.text;
        $('composer').requestSubmit();
      } catch (error) {
        if (session === voiceSession) {
          if (error.status === 422) {
            const prompt = 'Прости, я не расслышал вопрос. Можешь повторить?';
            displayQuestion(prompt);
            if (readAloud.checked) speakAnswer(prompt);
          } else showError(error.message);
        }
      } finally {
        if (session === voiceSession) {
          mic.disabled = $('send').disabled = false;
          speechStatus.textContent = '';
          $('question').readOnly = false;
        }
      }
    };
    recorder.start();
    $('send').disabled = true;
    recording = recorder;
    $('question').readOnly = true;
    micLabel(true);
    speechStatus.textContent = 'Слушаю · ещё раз нажмите микрофон для отправки · Esc для отмены';
    stopTimer = setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, 60000);
  } catch {
    stopMonitor?.();
    stream?.getTracks().forEach(track => track.stop());
    showError('Микрофон недоступен. Проверьте разрешение браузера или напишите вопрос.');
  } finally {
    if (session === voiceSession) mic.disabled = false;
  }
};
