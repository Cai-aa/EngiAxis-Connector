(function () {
  var STORAGE_KEY = 'engiaxis_doubao_fixed_url';
  var frame = document.getElementById('workspaceFrame');
  var setupView = document.getElementById('setupView');
  var statusText = document.getElementById('statusText');
  var urlInput = document.getElementById('urlInput');
  var btnConnect = document.getElementById('btnConnect');
  var btnRetry = document.getElementById('btnRetry');
  var btnOpenTab = document.getElementById('btnOpenTab');

  function isValidLoopbackUrl(raw) {
    if (!raw || typeof raw !== 'string') return false;
    try {
      var u = new URL(raw.trim());
      return u.protocol === 'http:' && (u.hostname === '127.0.0.1' || u.hostname === 'localhost') && Boolean(u.searchParams.get('token'));
    } catch (e) {
      return false;
    }
  }

  function readLocalPresetUrl() {
    return fetch(chrome.runtime.getURL('local-url.json'))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) { return data && typeof data.url === 'string' ? data.url.trim() : ''; })
      .catch(function () { return ''; });
  }

  function loadSavedUrl() {
    return new Promise(function (resolve) {
      if (!chrome || !chrome.storage || !chrome.storage.local) {
        resolve('');
        return;
      }
      chrome.storage.local.get([STORAGE_KEY], function (items) {
        resolve(items && typeof items[STORAGE_KEY] === 'string' ? items[STORAGE_KEY].trim() : '');
      });
    });
  }

  function saveUrl(url) {
    if (!chrome || !chrome.storage || !chrome.storage.local) return;
    var payload = {};
    payload[STORAGE_KEY] = url;
    chrome.storage.local.set(payload);
  }

  function showWorkspace(url) {
    setupView.style.display = 'none';
    frame.style.display = 'block';
    if (frame.src !== url) frame.src = url;
  }

  function showSetup(msg) {
    frame.style.display = 'none';
    setupView.style.display = 'flex';
    statusText.textContent = msg;
  }

  function probeAndOpen(candidateUrl) {
    if (!isValidLoopbackUrl(candidateUrl)) {
      showSetup('尚未获取到带令牌的本地固定地址。请运行 Install-Doubao.ps1，或在豆包对话中让连接器返回 uiUrl 后粘贴到下方。');
      return;
    }
    urlInput.value = candidateUrl;
    var parsed = new URL(candidateUrl);
    var healthUrl = parsed.origin + '/health';
    statusText.textContent = '正在连接 ' + parsed.origin + ' ...';
    fetch(healthUrl, { cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (data) {
        if (data && data.ok) {
          saveUrl(candidateUrl);
          showWorkspace(candidateUrl);
        } else {
          showSetup('本地服务响应异常，请确认豆包中的 EngiAxis 连接器已启用并重试。');
        }
      })
      .catch(function () {
        showSetup('尚未检测到运行中的 EngiAxis 豆包连接器服务（' + parsed.origin + '）。请先在豆包任务会话中启用连接器后点击「重新检测」。');
      });
  }

  function bootstrap() {
    Promise.all([loadSavedUrl(), readLocalPresetUrl()]).then(function (pair) {
      var saved = pair[0];
      var preset = pair[1];
      var chosen = isValidLoopbackUrl(preset) ? preset : saved;
      probeAndOpen(chosen);
    });
  }

  btnConnect.addEventListener('click', function () {
    var raw = (urlInput.value || '').trim();
    if (!isValidLoopbackUrl(raw)) {
      statusText.textContent = '请输入有效的本机固定链接（格式：http://127.0.0.1:48766/?token=...）。';
      return;
    }
    saveUrl(raw);
    probeAndOpen(raw);
  });

  btnRetry.addEventListener('click', function () {
    var raw = (urlInput.value || '').trim();
    if (isValidLoopbackUrl(raw)) {
      probeAndOpen(raw);
    } else {
      bootstrap();
    }
  });

  btnOpenTab.addEventListener('click', function () {
    var raw = (urlInput.value || '').trim();
    if (isValidLoopbackUrl(raw)) {
      window.open(raw, '_blank', 'noopener');
    } else {
      statusText.textContent = '请先填入或自动识别有效的本机固定链接。';
    }
  });

  bootstrap();
})();
