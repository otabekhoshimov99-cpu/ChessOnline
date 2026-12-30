(() => {
  'use strict';
  const tg = window.Telegram?.WebApp || null;
  const $ = (id) => document.getElementById(id);
  let pieceSvgSequence = 0;
  const levelNames = { beginner:'Новичок', medium:'Средний', expert:'Эксперт' };
  const arenaLevelNames = { arena_1:'Новичок', arena_2:'Лёгкий', arena_3:'Ученик', arena_4:'Средний', arena_5:'Тактик', arena_6:'Сильный', arena_7:'Мастер', arena_8:'Эксперт', arena_9:'Гроссмейстер', arena_10:'Невозможный' };
  const arenaLevelTimes = { arena_1:12, arena_2:11, arena_3:10, arena_4:9, arena_5:8, arena_6:7, arena_7:6, arena_8:5, arena_9:4, arena_10:3 };
  const achievements = [
    ['first_game','♟','Первый шаг','Сыграть первую партию'],['first_win','🏆','Первая победа','Выиграть партию'],
    ['ten_wins','⚔','10 побед','Одержать 10 побед'],['fifty_wins','👑','50 побед','Одержать 50 побед'],
    ['streak_3','🔥','Серия x3','Три победы подряд'],['streak_5','💎','Серия x5','Пять побед подряд'],
    ['silver_rating','🥈','Серебро','Достичь 1000 Elo'],['gold_rating','🥇','Золото','Достичь 1400 Elo']
  ];
  const countryFlags = { RU:'🇷🇺',NL:'🇳🇱',TJ:'🇹🇯',UZ:'🇺🇿',KZ:'🇰🇿',UA:'🇺🇦',BY:'🇧🇾',US:'🇺🇸',GB:'🇬🇧',DE:'🇩🇪',TR:'🇹🇷' };
  const settings = {
    sound: localStorage.getItem('chess_sound') !== 'false',
    threeD: localStorage.getItem('chess_3d') !== 'false',
    theme: ['royal','emerald','rose'].includes(localStorage.getItem('chess_theme')) ? localStorage.getItem('chess_theme') : 'royal',
    time: Number(localStorage.getItem('chess_time') || 10),
    pieceSkin: localStorage.getItem('chess_piece_skin') || 'classic',
    pieceColors: ['classic','red-green','blue-red'].includes(localStorage.getItem('chess_piece_colors')) ? localStorage.getItem('chess_piece_colors') : 'classic',
    avatar: localStorage.getItem('chess_avatar') || 'auto',
    avatarFrame: localStorage.getItem('chess_avatar_frame') || 'gold',
    notifications: localStorage.getItem('chess_notifications') === 'true',
  };
  let me = null, gameState = null, socket = null, selectedSquare = null, pendingPromotion = [], inviteUrl = '';
  let arenaProgressCache = null;
  let hintQuota = null, hintBusy = false, activeHintMove = null;
  let selectedLevel = 'medium', toastTimer = null, connecting = false, queuePoll = null, clockTicker = null, queueCountdownTimer = null, queueDeadline = 0, queueRun = 0, selectedOnlineTime = settings.time;
  // Prevent duplicate/stale clicks while a move is being confirmed by the server.
  let pendingMoveUci = '', pendingMoveTimeout = null;
  let currentScreen = 'home', replayData = null, currentReplayMatchId = null, replayColor = 'white';
  let pendingExitTarget = null, allowScreenExit = false, leaveAfterResign = false, exitLeaveTimer = null;
  let stateReceivedAt = Date.now(), lastFen = '', reconnectTimer = null, reconnectAttempts = 0, reconnectEnabled = true;
  // Active WebSocket round-trip monitor. The server already answers {type:'ping'} with {type:'pong'}.
  let networkPingTimer = null, pendingNetworkPingAt = 0, networkRttSamples = [], slowNetworkCount = 0, healthyNetworkCount = 0;
  let lastAnimatedMoveKey = '', resultShownGameId = '', activeAnalysisMatchId = '', activeAnalysisPly = 0;
  const devUser = (() => {
    let value = localStorage.getItem('chessonline_dev_user');
    if (!value) { value = (window.crypto?.randomUUID?.() || `guest-${Date.now()}-${Math.random().toString(16).slice(2)}`); localStorage.setItem('chessonline_dev_user', value); }
    return value;
  })();
  const devName = () => localStorage.getItem('chessonline_dev_name') || '';
  const telegramInitData = () => tg?.initData || '';
  const telegramUser = () => tg?.initDataUnsafe?.user || null;

  function expandTelegram() {
    if (!tg) return;
    try { tg.ready(); tg.expand(); } catch (_) {}
    // Newer Telegram clients expose fullscreen expansion; older clients safely keep expand().
    try { if (typeof tg.requestFullscreen === 'function' && tg.isFullscreen !== true) tg.requestFullscreen(); } catch (_) {}
    try { tg.setHeaderColor?.('#080e1b'); tg.setBackgroundColor?.('#080e1b'); } catch (_) {}
  }
  function updateViewportClass() {
    const viewportHeight = Number(tg?.viewportHeight || tg?.viewportStableHeight) || window.visualViewport?.height || window.innerHeight;
    const root = document.documentElement;
    root.style.setProperty('--app-height', `${viewportHeight}px`);

    // Telegram exposes separate device and content safe areas. Reserve the larger
    // inset on each edge so Telegram's close/context controls never cover the UI.
    const safe = tg?.safeAreaInset || {};
    const content = tg?.contentSafeAreaInset || {};
    const inset = (edge) => Math.max(0, Number(safe[edge]) || 0, Number(content[edge]) || 0);
    root.style.setProperty('--telegram-safe-top', `${inset('top')}px`);
    root.style.setProperty('--telegram-safe-bottom', `${inset('bottom')}px`);
    root.style.setProperty('--telegram-safe-left', `${inset('left')}px`);
    root.style.setProperty('--telegram-safe-right', `${inset('right')}px`);
  }
  expandTelegram();
  if (tg?.onEvent) {
    tg.onEvent('viewportChanged', updateViewportClass);
    tg.onEvent('safeAreaChanged', updateViewportClass);
    tg.onEvent('contentSafeAreaChanged', updateViewportClass);
    tg.onEvent('fullscreenChanged', updateViewportClass);
  }
  window.addEventListener('resize', updateViewportClass);
  window.addEventListener('offline', () => { if (networkWarningAllowed()) setNetworkWarning('offline'); });
  window.visualViewport?.addEventListener('resize', updateViewportClass);
  window.addEventListener('orientationchange', () => setTimeout(updateViewportClass, 160));
  updateViewportClass();

  function headers() {
    const result = { 'Content-Type': 'application/json' };
    if (telegramInitData()) result['X-Telegram-Init-Data'] = telegramInitData();
    else { result['X-Dev-User'] = devUser; if (devName()) result['X-Dev-Name'] = encodeURIComponent(devName()); }
    return result;
  }
  async function api(path, options = {}) {
    const response = await fetch(path, { ...options, headers: { ...headers(), ...(options.headers || {}) } });
    let data = {}; try { data = await response.json(); } catch (_) {}
    if (!response.ok) throw new Error(data.detail || 'Не удалось выполнить запрос.');
    return data;
  }
  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  }
  function showToast(message) {
    const el = $('toast'); if (!el) return;
    el.textContent = message; el.classList.add('show'); clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
  }
  function setConnection(connected, label) {
    const pill = $('connectionPill'); pill.classList.toggle('offline', !connected);
    $('connectionText').textContent = label || (connected ? 'СОЕДИНЕНИЕ АКТИВНО' : 'НЕТ СОЕДИНЕНИЯ');
  }
  function networkWarningAllowed() {
    return Boolean(gameState && !['bot','arena'].includes(gameState.mode) && ['active', 'waiting'].includes(gameState.status));
  }
  function setNetworkWarning(kind, detail = '') {
    const panel = $('networkWarning');
    if (!panel) return;
    if (!kind || !networkWarningAllowed()) {
      panel.hidden = true;
      panel.classList.remove('is-poor', 'is-offline');
      return;
    }
    panel.hidden = false;
    panel.classList.toggle('is-offline', kind === 'offline');
    panel.classList.toggle('is-poor', kind === 'poor');
    $('networkWarningTitle').textContent = kind === 'offline' ? 'Соединение потеряно' : kind === 'poor' ? 'Очень слабое интернет-соединение' : 'Интернет работает медленно';
    $('networkWarningText').textContent = detail || (kind === 'offline'
      ? 'Переподключаемся к серверу. Не закрывай партию.'
      : 'Возможны задержки ходов. Проверь подключение к интернету.');
  }
  function resetNetworkMonitor() {
    if (networkPingTimer) { clearInterval(networkPingTimer); networkPingTimer = null; }
    pendingNetworkPingAt = 0;
    networkRttSamples = [];
    slowNetworkCount = 0;
    healthyNetworkCount = 0;
  }
  function recordNetworkLatency(rtt) {
    const value = Math.max(0, Math.round(rtt));
    networkRttSamples.push(value);
    if (networkRttSamples.length > 5) networkRttSamples.shift();
    const average = Math.round(networkRttSamples.reduce((sum, item) => sum + item, 0) / networkRttSamples.length);
    slowNetworkCount = value >= 350 ? slowNetworkCount + 1 : Math.max(0, slowNetworkCount - 1);
    healthyNetworkCount = value <= 220 ? healthyNetworkCount + 1 : 0;

    if (value >= 700 || average >= 700) {
      setNetworkWarning('poor', `Задержка связи около ${average} мс. Ходы могут приходить с опозданием.`);
      healthyNetworkCount = 0;
    } else if (slowNetworkCount >= 2 || average >= 450) {
      setNetworkWarning('slow', `Задержка связи около ${average} мс. Ходы могут приходить с опозданием.`);
      healthyNetworkCount = 0;
    } else if (healthyNetworkCount >= 3) {
      setNetworkWarning('');
    }
  }
  function sendNetworkPing(targetSocket) {
    if (socket !== targetSocket || targetSocket.readyState !== WebSocket.OPEN || !networkWarningAllowed()) return;
    const now = performance.now();
    if (pendingNetworkPingAt) {
      const waiting = now - pendingNetworkPingAt;
      if (waiting < 8000) return;
      pendingNetworkPingAt = 0;
      recordNetworkLatency(Math.min(waiting, 1500));
    }
    pendingNetworkPingAt = now;
    try { targetSocket.send(JSON.stringify({ type: 'ping' })); }
    catch (_) { pendingNetworkPingAt = 0; setNetworkWarning('offline'); }
  }
  function startNetworkMonitor(targetSocket) {
    resetNetworkMonitor();
    setNetworkWarning('');
    if (!networkWarningAllowed()) return;
    sendNetworkPing(targetSocket);
    networkPingTimer = setInterval(() => sendNetworkPing(targetSocket), 4000);
  }
  function flag(code) { return countryFlags[code] || '🌍'; }
  function avatarMarkup(player, fallback = '♙') {
    const frame = ['gold','blue','emerald','crimson','none'].includes(player?.avatar_frame) ? player.avatar_frame : 'gold';
    const chosen = ['♙','♞','♛','🦊','🐺','👑'].includes(player?.avatar_style) ? player.avatar_style : fallback;
    const usePhoto = player?.avatar_style === 'auto' || !player?.avatar_style;
    const content = usePhoto && player?.avatar_url
      ? `<img src="${escapeHtml(player.avatar_url)}" alt="" loading="lazy">`
      : escapeHtml(chosen);
    return `<span class="avatar-visual frame-${frame}">${content}</span>`;
  }
  function currentUserName() { return me?.name || telegramUser()?.first_name || devName() || 'Игрок'; }

  function setNavActive(name) {
    document.querySelectorAll('.nav-item').forEach(button => button.classList.toggle('active', button.dataset.nav === name));
  }
  function showScreen(name) {
    if (name !== 'game' && currentScreen === 'game' && !['bot','arena'].includes(gameState?.mode) && (gameState?.status === 'active' || gameState?.status === 'waiting') && !allowScreenExit) {
      pendingExitTarget = name;
      configureExitDialog(gameState.status === 'waiting');
      showModal('exitGameModal');
      return false;
    }
    if (allowScreenExit) allowScreenExit = false;
    const screens = ['home','friends','leaders','arena','profile','settings','game','replay'];
    screens.forEach(key => {
      const el = $(`${key}Screen`); if (!el) return;
      const active = key === name; el.hidden = !active; el.classList.toggle('active', active);
    });
    currentScreen = name;
    $('bottomNav').hidden = name === 'game' || name === 'replay';
    setNavActive(name === 'game' || name === 'replay' ? '' : name);
    if (name === 'home') $('bottomNav').hidden = false;
    if (name !== 'game' && socket && socket.readyState === WebSocket.OPEN && name !== 'replay') { /* preserve game socket for navigation */ }
  }
  function showModal(id) { $(id).hidden = false; }
  function hideModal(id) { $(id).hidden = true; }
  document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => hideModal(button.dataset.close)));
  document.querySelectorAll('.modal-backdrop').forEach(backdrop => backdrop.addEventListener('click', event => { if (event.target === backdrop) backdrop.hidden = true; }));

  async function loadMe() {
    try {
      const data = await api('/api/me'); me = data.profile;
      if (!telegramInitData() && me?.name?.startsWith('Игрок ') && devName()) me.name = devName();
      renderMe(data.achievements || []);
      await Promise.all([loadFriendsSummary(), loadProfileData()]);
      setConnection(true, 'ГОТОВ К ИГРЕ');
    } catch (error) {
      showToast(error.message);
      setConnection(false, 'НЕТ СОЕДИНЕНИЯ');
    }
  }
  function renderMe(earned = []) {
    if (!me) return;
    settings.avatar = me.avatar_style || settings.avatar || 'auto';
    settings.avatarFrame = me.avatar_frame || settings.avatarFrame || 'gold';
    localStorage.setItem('chess_avatar', settings.avatar);
    localStorage.setItem('chess_avatar_frame', settings.avatarFrame);
    $('welcomeName').textContent = (me.name || 'Игрок').split(' ')[0];
    if ($('welcomeNameHome')) $('welcomeNameHome').textContent = (me.name || 'Игрок').split(' ')[0];
    $('topRating').textContent = me.rating;
    $('profileName').textContent = me.name;
    renderLeagueCard(me);
    $('profileUsername').textContent = me.username ? `@${me.username}` : `ID: ${me.user_id}`;
    $('profileRank').textContent = me.rank;
    $('profileRating').textContent = `${me.rating} Elo`;
    $('profileLevel').textContent = me.level;
    $('statWins').textContent = me.wins;
    $('statLosses').textContent = me.losses;
    $('statDraws').textContent = me.draws;
    $('statWinRate').textContent = `${me.win_rate}%`;
    $('currentStreak').textContent = `${me.win_streak} подряд`;
    $('bestStreak').textContent = me.best_streak;
    $('statusSelect').value = me.status || 'Свободен';
    $('countrySelect').value = me.country_code || '';
    applyProfileAppearance();
    renderAchievements(earned);
  }
  function renderLeagueCard(player) {
    const thresholds = [
      { name: 'Бронза', min: 0, max: 1000 },
      { name: 'Серебро', min: 1000, max: 1400 },
      { name: 'Золото', min: 1400, max: 1800 },
      { name: 'Мастер', min: 1800, max: 2200 },
      { name: 'Гроссмейстер', min: 2200, max: 2600 }
    ];
    const rating = Math.max(0, Number(player.rating || 1200));
    const tier = thresholds.find((item, index) => rating < item.max || index === thresholds.length - 1) || thresholds[0];
    const progress = Math.max(0, Math.min(100, ((rating - tier.min) / (tier.max - tier.min)) * 100));
    $('leagueRank').textContent = player.rank || tier.name;
    $('leagueCurrent').textContent = String(rating);
    $('leagueNext').textContent = rating >= 2600 ? 'MAX' : String(tier.max);
    $('leagueProgress').style.width = `${progress}%`;
  }
  function applyProfileAppearance() {
    if (!me) return;
    const avatarMap = {'♙':'♙','♞':'♞','♛':'♛','🦊':'🦊','🐺':'🐺','👑':'👑'};
    const allowedAvatars = ['auto', ...Object.keys(avatarMap)];
    const allowedFrames = ['gold','blue','emerald','crimson','none'];
    const avatar = allowedAvatars.includes(settings.avatar) ? settings.avatar : 'auto';
    const frame = allowedFrames.includes(settings.avatarFrame) ? settings.avatarFrame : 'gold';
    settings.avatar = avatar;
    settings.avatarFrame = frame;

    const useTelegramPhoto = avatar === 'auto' && Boolean(me.avatar_url);
    const chosenAvatar = avatarMap[avatar] || '♙';
    const setAvatar = (fallback, image) => {
      fallback.hidden = useTelegramPhoto;
      fallback.textContent = avatar === 'auto' ? '♙' : chosenAvatar;
      image.hidden = !useTelegramPhoto;
      if (useTelegramPhoto && image.src !== me.avatar_url) image.src = me.avatar_url;
      if (!useTelegramPhoto) image.removeAttribute('src');
    };
    setAvatar($('topAvatarFallback'), $('topAvatarImage'));
    setAvatar($('profileAvatarFallback'), $('profileAvatarImage'));

    ['topAvatar','profileAvatar'].forEach(id => {
      const el = $(id);
      el.classList.remove('frame-gold','frame-blue','frame-emerald','frame-crimson','frame-none');
      el.classList.add(`frame-${frame}`);
      el.dataset.avatarStyle = avatar;
      el.dataset.avatarFrame = frame;
    });
    const hero = $('profileHeroCard');
    if (hero) {
      hero.classList.remove('profile-color-gold','profile-color-blue','profile-color-emerald','profile-color-crimson','profile-color-none');
      hero.classList.add(`profile-color-${frame}`);
    }
    $('avatarChoices')?.querySelectorAll('[data-avatar]').forEach(button => {
      const selected = button.dataset.avatar === avatar;
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
    $('frameChoices')?.querySelectorAll('[data-frame]').forEach(button => {
      const selected = button.dataset.frame === frame;
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
  }

  async function saveProfileAppearance(settingKey, profileField, value) {
    const previous = settings[settingKey];
    const storageKey = settingKey === 'avatarFrame' ? 'chess_avatar_frame' : 'chess_avatar';
    settings[settingKey] = value;
    localStorage.setItem(storageKey, value);
    if (me) me[profileField] = value;
    applyProfileAppearance();
    try {
      const payload = profileField === 'avatar_style' ? {avatar_style:value} : {avatar_frame:value};
      const data = await api('/api/profile', {method:'PATCH', body:JSON.stringify(payload)});
      if (!data.profile) throw new Error('Сервер не вернул обновлённый профиль.');
      me = data.profile;
      settings.avatar = me.avatar_style || settings.avatar;
      settings.avatarFrame = me.avatar_frame || settings.avatarFrame;
      localStorage.setItem('chess_avatar', settings.avatar);
      localStorage.setItem('chess_avatar_frame', settings.avatarFrame);
      applyProfileAppearance();
      showToast(settingKey === 'avatar' ? 'Аватар сохранён.' : 'Цвет профиля сохранён.');
    } catch (error) {
      settings[settingKey] = previous;
      if (me) me[profileField] = previous;
      if (previous == null) localStorage.removeItem(storageKey); else localStorage.setItem(storageKey, previous);
      applyProfileAppearance();
      showToast(error.message || 'Не удалось сохранить оформление профиля.');
    }
  }

  async function loadProfileData() {
    const [stats, history, earned] = await Promise.all([
      api('/api/stats').catch(() => ({ rating_history: [] })),
      api('/api/history').catch(() => ({ matches: [] })),
      api('/api/achievements').catch(() => ({ earned: [] })),
    ]);
    renderRatingChart(stats.rating_history || []);
    renderAchievements((earned.earned || []).map(x => x.achievement_id));
    renderMatchHistory(history.matches || []);
  }
  function renderAchievements(earnedList) {
    const earned = new Set(earnedList);
    $('achievementCount').textContent = `${earned.size} / ${achievements.length}`;
    $('achievementGrid').innerHTML = achievements.map(([id, icon, name, desc]) => `
      <div class="achievement-item ${earned.has(id) ? 'earned' : ''}" title="${escapeHtml(desc)}"><span class="achievement-icon">${icon}</span><strong>${escapeHtml(name)}</strong><small>${earned.has(id) ? 'Получено' : escapeHtml(desc)}</small></div>`).join('');
  }
  function renderRatingChart(events) {
    const el = $('ratingChart');
    if (!events.length) { el.innerHTML = '<span class="empty-chart">Сыграй первую рейтинговую партию.</span>'; return; }
    const values = events.map(x => Number(x.rating_after));
    if (values.length === 1) values.unshift(1200);
    const min = Math.min(...values) - 25, max = Math.max(...values) + 25;
    const width = 620, height = 108, pad = 8;
    const points = values.map((value, index) => {
      const x = pad + index * (width - 2 * pad) / Math.max(1, values.length - 1);
      const y = height - pad - ((value - min) / Math.max(1, max - min)) * (height - 2 * pad);
      return [x, y];
    });
    const path = points.map((point, index) => `${index ? 'L' : 'M'}${point[0].toFixed(1)},${point[1].toFixed(1)}`).join(' ');
    const area = `${path} L${points[points.length - 1][0]},${height} L${points[0][0]},${height} Z`;
    el.innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="График рейтинга"><defs><linearGradient id="ratingFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#e5b967" stop-opacity=".28"/><stop offset="1" stop-color="#e5b967" stop-opacity="0"/></linearGradient></defs><path class="chart-grid" d="M0 27H620 M0 54H620 M0 81H620"/><path class="chart-area" d="${area}"/><path class="chart-line" d="${path}"/><circle cx="${points[points.length-1][0]}" cy="${points[points.length-1][1]}" r="3.8" fill="#f4d18c"/></svg>`;
  }
  function renderMatchHistory(matches) {
    const el = $('matchHistory');
    if (!matches.length) { el.innerHTML = '<div class="empty-state">Здесь появятся сыгранные партии.</div>'; return; }
    el.innerHTML = matches.map(match => {
      const won = match.my_color === 'white' ? match.result === '1-0' : match.result === '0-1';
      const draw = match.result === '1/2-1/2';
      const cls = draw ? 'draw' : won ? 'win' : 'loss';
      const symbol = draw ? '½' : won ? '✓' : '×';
      const delta = Number(match.rating_delta || 0);
      return `<button class="match-row" data-replay="${escapeHtml(match.match_id)}"><span class="match-result ${cls}">${symbol}</span><span class="match-details"><strong>${escapeHtml(match.opponent_name || 'Соперник')}</strong><small>${match.mode === 'arena' ? 'Арена ботов' : match.mode === 'bot' ? 'Бот' : 'Онлайн'} · ${new Date(match.created_at * 1000).toLocaleDateString('ru-RU')}</small></span><span class="match-delta ${delta > 0 ? 'positive' : delta < 0 ? 'negative' : ''}">${delta ? `${delta > 0 ? '+' : ''}${delta}` : '—'}</span></button>`;
    }).join('');
    el.querySelectorAll('[data-replay]').forEach(button => button.addEventListener('click', () => openReplay(button.dataset.replay)));
  }
  async function loadFriendsSummary() {
    const data = await api('/api/friends').catch(() => ({ friends: [], incoming: [], outgoing: [] }));
    $('friendCount').textContent = data.friends.length;
    if ($('friendCountHome')) $('friendCountHome').textContent = data.friends.length;
    $('friendsCountLabel').textContent = data.friends.length;
  }

  function applySettings() {
    const boardPalettes = {
      royal:['#d8c49e','#72563e'], emerald:['#d3d9bd','#55775f'], rose:['#f0d7d9','#986b79']
    };
    const palette = boardPalettes[settings.theme] || boardPalettes.royal;
    document.documentElement.style.setProperty('--sq-light', palette[0]);
    document.documentElement.style.setProperty('--sq-dark', palette[1]);
    document.documentElement.dataset.pieceSkin = settings.pieceSkin;
    document.documentElement.dataset.pieceColors = settings.pieceColors;
    document.documentElement.dataset.boardTheme = settings.theme;
    $('soundToggle').checked = settings.sound; $('threeDToggle').checked = settings.threeD;
    $('notificationToggle').checked = settings.notifications;
    $('notificationHelp').textContent = ('Notification' in window) ? 'Показывать системные уведомления, когда приложение свернуто' : 'Этот браузер не поддерживает системные уведомления';
    $('notificationToggle').disabled = !('Notification' in window);
    document.querySelectorAll('.theme-option').forEach(button => button.classList.toggle('selected', button.dataset.theme === settings.theme));
    $('pieceColorChoices')?.querySelectorAll('[data-piece-colors]').forEach(button => button.classList.toggle('selected', button.dataset.pieceColors === settings.pieceColors));
    $('pieceSkins')?.querySelectorAll('[data-skin]').forEach(button => button.classList.toggle('selected', button.dataset.skin === settings.pieceSkin));
    $('timePills').querySelectorAll('button').forEach(button => button.classList.toggle('selected', Number(button.dataset.time) === settings.time));
    $('boardWrap')?.classList.toggle('board-3d', settings.threeD);
    $('replayBoard')?.parentElement?.classList.toggle('board-3d', settings.threeD);
    applyProfileAppearance();
  }
  function persistSetting(key, value) {
    settings[key] = value;
    const storageKey = key === 'threeD' ? '3d' : key === 'pieceSkin' ? 'piece_skin' : key === 'pieceColors' ? 'piece_colors' : key === 'avatarFrame' ? 'avatar_frame' : key;
    localStorage.setItem(`chess_${storageKey}`, String(value));
    applySettings();
  }
  async function setNotificationsEnabled(enabled) {
    if (!enabled) { persistSetting('notifications', false); showToast('Уведомления выключены.'); return; }
    if (!('Notification' in window)) { showToast('Этот браузер не поддерживает системные уведомления.'); applySettings(); return; }
    try {
      const permission = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
      if (permission !== 'granted') { settings.notifications = false; localStorage.setItem('chess_notifications','false'); applySettings(); showToast('Разрешение на уведомления не выдано.'); return; }
      persistSetting('notifications', true); showToast('Уведомления включены.');
    } catch (_) { settings.notifications = false; applySettings(); showToast('Не удалось включить уведомления.'); }
  }
  function dispatchNotification(title, body) {
    if (!settings.notifications || !('Notification' in window) || Notification.permission !== 'granted') return;
    try {
      const notification = new Notification(title, {body, icon: me?.avatar_url || undefined, tag:'chessonline-game'});
      notification.onclick = () => { window.focus(); notification.close(); };
    } catch (_) { /* Telegram WebViews may block the Notification API. */ }
  }

  async function loadFriends() {
    showScreen('friends');
    const data = await api('/api/friends');
    $('friendCount').textContent = data.friends.length; $('friendsCountLabel').textContent = data.friends.length;
    const renderRows = (items, mode) => items.length ? items.map(item => `
      <div class="list-row"><div class="list-avatar">${avatarMarkup(item)}${item.online ? '<i class="online-dot"></i>' : ''}</div><div class="list-user"><strong>${escapeHtml(item.name)}</strong><small>${item.online ? escapeHtml(item.status || 'Свободен') : 'Не в сети'} · ${escapeHtml(rankLabel(item.rating))}</small></div><div class="list-rating"><strong>${item.rating || 1200}</strong><small>ELO</small></div>${mode === 'friend' ? `<button class="row-action" data-invite-friend="${escapeHtml(item.user_id)}">Позвать</button>` : mode === 'incoming' ? `<button class="row-action" data-accept-friend="${escapeHtml(item.user_id)}">Принять</button>` : '<span class="row-action muted">Ожидает</span>'}</div>`).join('') : '<div class="empty-state">Пока пусто.</div>';
    $('friendsList').innerHTML = renderRows(data.friends, 'friend');
    $('incomingFriends').innerHTML = renderRows(data.incoming, 'incoming');
    document.querySelectorAll('[data-invite-friend]').forEach(button => button.addEventListener('click', async () => { const friendId = button.dataset.inviteFriend; const game = await createGame('friend'); if (!game) return; try { const result = await api(`/api/games/${encodeURIComponent(game.game_id)}/invite/${encodeURIComponent(friendId)}`, {method:'POST'}); showToast(result.message); } catch (e) { showToast(e.message); } }));
    document.querySelectorAll('[data-accept-friend]').forEach(button => button.addEventListener('click', async () => { try { await api(`/api/friends/${encodeURIComponent(button.dataset.acceptFriend)}/accept`, {method:'POST'}); showToast('Теперь вы друзья!'); loadFriends(); } catch (e) { showToast(e.message); } }));
  }
  function rankLabel(rating) { const n = Number(rating || 1200); return n < 1000 ? 'Бронза' : n < 1400 ? 'Серебро' : n < 1800 ? 'Золото' : n < 2200 ? 'Мастер' : 'Гроссмейстер'; }
  async function searchPlayers() {
    const q = $('playerSearch').value.trim(); if (q.length < 2) { showToast('Введи минимум два символа.'); return; }
    const data = await api(`/api/players/search?q=${encodeURIComponent(q)}`);
    $('searchResults').hidden = false;
    $('searchResults').innerHTML = data.players.length ? data.players.map(item => `<div class="list-row"><div class="list-avatar">${avatarMarkup(item)}${item.online ? '<i class="online-dot"></i>' : ''}</div><div class="list-user"><strong>${escapeHtml(item.name)}</strong><small>${item.username ? '@' + escapeHtml(item.username) : 'Игрок ChessOnline'}</small></div><div class="list-rating"><strong>${item.rating}</strong><small>ELO</small></div><button class="row-action" data-add-friend="${escapeHtml(item.user_id)}">Добавить</button></div>`).join('') : '<div class="empty-state">Игроки не найдены.</div>';
    $('searchResults').querySelectorAll('[data-add-friend]').forEach(button => button.addEventListener('click', async () => { try { const result = await api('/api/friends/request', {method:'POST', body:JSON.stringify({user_id:button.dataset.addFriend})}); showToast(result.status === 'accepted' ? 'Вы теперь друзья!' : 'Заявка отправлена.'); loadFriends(); } catch (e) { showToast(e.message); } }));
  }

  async function loadLeaderboard(period = 'all') {
    const data = await api(`/api/leaderboard?period=${period}`);
    const el = $('leaderboardList');
    el.innerHTML = data.players.length ? data.players.map((player, index) => `<button class="leader-row" data-player-id="${escapeHtml(player.user_id)}"><span class="leader-place">${index + 1}</span><span class="list-avatar">${avatarMarkup(player)}</span><span class="leader-person"><strong>${escapeHtml(player.name)}</strong><small>${escapeHtml(rankLabel(player.rating))} · ур. ${player.level || 1}</small></span><span class="leader-score"><strong>${period === 'all' ? player.rating : `${player.score > 0 ? '+' : ''}${player.score}`}</strong><small>${period === 'all' ? 'ELO' : 'ELO ЗА ПЕРИОД'}</small></span></button>`).join('') : '<div class="empty-state">Пока нет игроков в этом рейтинге.</div>';
    el.querySelectorAll('[data-player-id]').forEach(button => button.addEventListener('click', () => openPlayerProfile(button.dataset.playerId)));
  }

  async function loadArena() {
    const data = await api('/api/arena');
    arenaProgressCache = data;

    // Support both the v14.9 and v15.0 markup while mixed cached files are in use.
    const ratingNode = $('arenaGlobalRating') || document.querySelector('.arena-summary-top strong');
    if (ratingNode) ratingNode.textContent = String(data.global_rating ?? me?.rating ?? 1200);
    const winsNode = $('arenaTotalWins');
    if (winsNode) winsNode.textContent = String(data.total_wins || 0);
    const badgesNode = $('arenaBadgeCount');
    if (badgesNode) badgesNode.textContent = `${(data.badges || []).length} / 10`;
    const unlockedNode = $('arenaUnlockedCount');
    if (unlockedNode) unlockedNode.textContent = `${data.highest_unlocked || 1} / 10`;
    const el = $('arenaLevels') || document.querySelector('.arena-level-grid');
    if (!el) {
      showToast('Не найден контейнер списка уровней. Обнови файлы интерфейса.');
      return;
    }
    const levels = Array.isArray(data.levels) ? data.levels : [];
    el.innerHTML = levels.length ? levels.map(level => `
      <button type="button" class="arena-level-card ${level.unlocked ? 'unlocked' : 'locked'} ${level.earned ? 'earned' : ''}" data-arena-level="${level.number}" ${level.unlocked ? '' : 'disabled'}>
        <span class="arena-level-icon">${level.earned ? '🏅' : escapeHtml(level.icon)}</span>
        <span class="arena-level-copy"><strong>${level.number}. ${escapeHtml(level.name)}</strong><small>${escapeHtml(level.description)}</small><small class="arena-level-time">⏱ ${Number(level.time_control || arenaLevelTimes[level.id] || 10)} мин тебе · бот без таймера</small></span>
        <span class="arena-level-reward">+${Number(level.reward || 0)} к рейтингу${level.earned ? ' · значок получен' : ''}</span>
      </button>`).join('') : '<div class="empty-state">Уровни арены пока недоступны. Обнови страницу.</div>';
    el.querySelectorAll('[data-arena-level]:not([disabled])').forEach(button => button.addEventListener('click', () => createGame('arena', `arena_${button.dataset.arenaLevel}`)));
  }
  async function openArena() {
    showScreen('arena');
    const levelsNode = $('arenaLevels') || document.querySelector('.arena-level-grid');
    if (levelsNode) levelsNode.innerHTML = '<div class="empty-state">Загружаем арену...</div>';
    try { await loadArena(); }
    catch (error) {
      if (levelsNode) levelsNode.innerHTML = `<div class="empty-state">${escapeHtml(error.message || 'Не удалось загрузить арену.')}</div>`;
      else showToast(error.message || 'Не удалось открыть список уровней.');
    }
  }
  async function openPlayerProfile(userId) {
    try {
      const data = await api(`/api/profile/${encodeURIComponent(userId)}`); const p = data.profile;
      const friendAction = userId === me?.user_id ? '' : `<div class="player-modal-actions"><button class="gold-button full-button" id="modalAddFriend">Добавить в друзья</button></div>`;
      $('playerModalContent').innerHTML = `<div class="player-modal-head"><div class="profile-avatar">${avatarMarkup(p)}</div><div><strong>${escapeHtml(p.name)} ${flag(p.country_code)}</strong><small>${escapeHtml(p.rank)} · ${p.rating} Elo · уровень ${p.level}</small></div></div><div class="player-modal-stats"><div><strong>${p.wins}</strong><small>ПОБЕДЫ</small></div><div><strong>${p.losses}</strong><small>ПОРАЖЕНИЯ</small></div><div><strong>${p.win_rate}%</strong><small>ВИНРЕЙТ</small></div></div><div class="streak-row"><span>🔥 Серия сейчас</span><strong>${p.win_streak} подряд</strong><span>Лучшая: <b>${p.best_streak}</b></span></div>${friendAction}`;
      if ($('modalAddFriend')) $('modalAddFriend').addEventListener('click', async () => { try { const result = await api('/api/friends/request',{method:'POST',body:JSON.stringify({user_id:userId})}); showToast(result.status === 'accepted' ? 'Вы теперь друзья!' : 'Заявка отправлена.'); hideModal('playerModal'); } catch(e) { showToast(e.message); } });
      showModal('playerModal');
    } catch (error) { showToast(error.message); }
  }

  function updatePlayerStatusInSettings() {
    $('statusSelect').addEventListener('change', saveBasicSettings);
    $('countrySelect').addEventListener('change', saveBasicSettings);
  }
  async function saveBasicSettings() {
    try {
      const data = await api('/api/profile', {method:'PATCH', body:JSON.stringify({status:$('statusSelect').value, country_code:$('countrySelect').value})});
      me = data.profile; $('topRating').textContent = me.rating; $('homeRank').textContent = me.rank.toUpperCase(); showToast('Настройки профиля сохранены.');
    } catch (e) { showToast(e.message); }
  }

  function syncExitProtection(state = gameState) {
    if (!tg) return;
    const protect = Boolean(state && state.status === 'active' && !['bot','arena'].includes(state.mode));
    try {
      if (protect) tg.enableClosingConfirmation?.();
      else tg.disableClosingConfirmation?.();
    } catch (_) {}
    try {
      if (protect && currentScreen === 'game') tg.BackButton?.show?.();
      else tg.BackButton?.hide?.();
    } catch (_) {}
  }

  function configureExitDialog(waiting) {
    const title = $('exitGameTitle');
    const description = $('exitGameDescription');
    const resign = $('resignAndExitBtn');
    const cancelInvite = $('cancelInviteBtn');
    if (waiting) {
      title.textContent = 'Друг ещё не присоединился';
      description.textContent = 'Остаться и ждать — приглашение продолжит работать. Отменить приглашение — старая ссылка станет недействительной.';
      resign.hidden = true;
      cancelInvite.hidden = false;
      $('continueGameBtn').textContent = 'Остаться и ждать';
    } else {
      title.textContent = 'Не уходи из игры';
      description.textContent = 'Если покинуть онлайн-партию, это будет считаться поражением. Можешь продолжить игру или сдаться и выйти.';
      resign.hidden = false;
      cancelInvite.hidden = true;
      $('continueGameBtn').textContent = 'Продолжить игру';
    }
  }

  function requestLeaveGame() {
    if (currentScreen !== 'game') return showScreen('home');
    if (gameState?.mode === 'friend' && gameState?.status === 'waiting') {
      pendingExitTarget = 'home';
      configureExitDialog(true);
      showModal('exitGameModal');
      return;
    }
    if (gameState?.status === 'active' && !['bot','arena'].includes(gameState.mode)) {
      pendingExitTarget = 'home';
      configureExitDialog(false);
      showModal('exitGameModal');
      return;
    }
    showHome();
    clearGameUrl();
  }

  async function cancelInviteAndLeaveGame() {
    const gameId = gameState?.game_id;
    try {
      if (gameId) await api(`/api/games/${encodeURIComponent(gameId)}/invite`, {method:'DELETE'});
      allowScreenExit = true;
      hideModal('exitGameModal');
      showHome();
      clearGameUrl();
      gameState = null;
      inviteUrl = '';
      syncExitProtection(null);
      showToast('Приглашение отменено. Старая ссылка больше не работает.');
    } catch (error) { showToast(error.message); }
  }

  function finishLeaveAfterResign() {
    if (exitLeaveTimer) { clearTimeout(exitLeaveTimer); exitLeaveTimer = null; }
    leaveAfterResign = false;
    pendingExitTarget = null;
    allowScreenExit = true;
    hideModal('exitGameModal');
    showHome();
    clearGameUrl();
    syncExitProtection(null);
  }

  function resignAndLeaveGame() {
    if (!gameState || gameState.status !== 'active') { requestLeaveGame(); return; }
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      showToast('Нет соединения с сервером. Восстанови связь, чтобы сдаться.');
      return;
    }
    leaveAfterResign = true;
    hideModal('exitGameModal');
    try { socket.send(JSON.stringify({type:'resign'})); }
    catch (_) { leaveAfterResign = false; showToast('Не удалось отправить сдачу.'); return; }
    // The server normally confirms immediately. The fallback prevents the screen
    // from getting stuck if the network drops after the resign message is sent.
    exitLeaveTimer = setTimeout(finishLeaveAfterResign, 1300);
  }

  // Game flow
  function showGame() { showScreen('game'); $('bottomNav').hidden = true; }
  function showHome() { showScreen('home'); selectedSquare = null; pendingPromotion = []; $('promotionPanel').hidden = true; clearPendingMove(); resetNetworkMonitor(); setNetworkWarning(''); reconnectEnabled = false; if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; } if (socket) { socket.close(); socket = null; } }
  function getStartGameId() {
    const params = new URLSearchParams(location.search);
    const queryId = params.get('game'); if (queryId) return queryId;
    const start = tg?.initDataUnsafe?.start_param || params.get('tgWebAppStartParam') || params.get('startapp') || '';
    if (start.startsWith('game_')) return start.slice(5);
    return localStorage.getItem('chessonline_active_game') || '';
  }
  function openGameUrl(gameId) {
    const url = new URL(location.href); url.searchParams.set('game', gameId); history.replaceState({}, '', url.toString());
    localStorage.setItem('chessonline_active_game', gameId);
  }
  function clearGameUrl() {
    const url = new URL(location.href); url.searchParams.delete('game'); history.replaceState({}, '', url.toString()); localStorage.removeItem('chessonline_active_game');
  }
  function renderHintControls() {
    const card = $('hintCard');
    if (!card) return;
    const visible = Boolean(gameState && gameState.status === 'active');
    card.hidden = !visible;
    if (!visible) return;
    const hintButton = $('hintBtn');
    const buyButton = $('buyHintsBtn');
    const quotaText = $('hintQuotaText');
    const message = $('hintMessage');
    const quota = hintQuota;
    const myTurn = Boolean(gameState.is_my_turn);
    if (hintButton) hintButton.disabled = hintBusy || !myTurn || !quota || Number(quota.total_remaining || 0) <= 0;
    if (hintButton) hintButton.textContent = hintBusy ? 'Ищем ход…' : 'Показать ход';
    if (quotaText) {
      if (!quota) quotaText.textContent = 'Загружаем количество подсказок…';
      else if (quota.free_remaining > 0) quotaText.textContent = `Бесплатно: ${quota.free_remaining} из 3 за 24 часа${quota.paid_remaining ? ` · куплено: ${quota.paid_remaining}` : ''}`;
      else if (quota.paid_remaining > 0) quotaText.textContent = `Купленных подсказок осталось: ${quota.paid_remaining}`;
      else quotaText.textContent = 'Бесплатные попытки закончились. Ещё 3 подсказки — 10 ⭐.';
    }
    if (buyButton) buyButton.hidden = !quota || (quota.free_remaining > 0 || quota.paid_remaining > 0);
    if (message && activeHintMove && activeHintMove.game_id === gameState.game_id && activeHintMove.fen === gameState.fen) {
      message.textContent = `Рекомендуемый ход: ${activeHintMove.san} (${activeHintMove.uci.slice(0,2)} → ${activeHintMove.uci.slice(2,4)})`;
    } else if (message && !activeHintMove) {
      message.textContent = myTurn ? 'Подсказка подсветит один сильный ход.' : 'Подсказка доступна в твой ход.';
    }
  }

  async function refreshHintQuota() {
    try {
      hintQuota = await api('/api/hints');
      renderHintControls();
      return hintQuota;
    } catch (error) {
      showToast(error.message || 'Не удалось загрузить подсказки.');
      return null;
    }
  }

  async function requestHint() {
    if (!gameState || gameState.status !== 'active') return;
    if (!gameState.is_my_turn) { showToast('Подсказка доступна только в твой ход.'); return; }
    if (hintBusy) return;
    hintBusy = true; renderHintControls();
    try {
      const data = await api(`/api/games/${encodeURIComponent(gameState.game_id)}/hint`, {method:'POST', body:'{}'});
      if (!gameState || gameState.game_id !== data.game_id || gameState.fen !== data.fen) {
        await refreshHintQuota();
        showToast('Позиция уже изменилась. Подсказка не применена.');
        return;
      }
      activeHintMove = {game_id:data.game_id, fen:data.fen, uci:data.uci, san:data.san};
      hintQuota = data.quota;
      renderBoard(); renderHintControls();
      showToast(`Подсказка: ${data.san}. Ход подсвечен на доске.`);
    } catch (error) {
      await refreshHintQuota();
      showToast(error.message || 'Не удалось получить подсказку.');
    } finally {
      hintBusy = false; renderHintControls();
    }
  }

  async function buyHintPack() {
    if (!tg || typeof tg.openInvoice !== 'function') {
      showToast('Покупка подсказок за Telegram Stars доступна только внутри Telegram.');
      return;
    }
    const button = $('buyHintsBtn');
    if (button) { button.disabled = true; button.textContent = 'Создаём счёт…'; }
    try {
      const invoice = await api('/api/hints/invoice', {method:'POST', body:'{}'});
      tg.openInvoice(invoice.invoice_url, (status) => {
        if (status === 'paid' || status === 'pending') {
          showToast(status === 'paid' ? 'Оплата принята. Начисляем 3 подсказки…' : 'Платёж обрабатывается. Подсказки появятся после подтверждения.');
          setTimeout(() => refreshHintQuota(), 1200);
          setTimeout(() => refreshHintQuota(), 4000);
        } else if (status === 'failed') {
          showToast('Telegram не завершил оплату. Попробуй ещё раз.');
        }
      });
    } catch (error) {
      showToast(error.message || 'Не удалось создать счёт на оплату.');
    } finally {
      if (button) { button.disabled = false; button.textContent = '+3 за 10 ⭐'; }
    }
  }

  async function createGame(mode, level = 'medium') {
    if (connecting) return; connecting = true; setConnection(false, 'СОЗДАЁМ ПАРТИЮ');
    try {
      const arenaTime = mode === 'arena' ? Number(arenaProgressCache?.levels?.find(item => item.id === level)?.time_control || arenaLevelTimes[level] || 10) : settings.time;
      const data = await api('/api/games', {method:'POST', body:JSON.stringify({mode, level, time_control:arenaTime})});
      inviteUrl = data.invite_url || ''; gameState = data.state; openGameUrl(data.game_id); showGame(); renderState(gameState); refreshHintQuota(); connectSocket(data.game_id); return data;
    } catch (error) { showToast(error.message); setConnection(false, 'НЕ УДАЛОСЬ ПОДКЛЮЧИТЬСЯ'); }
    finally { connecting = false; }
  }
  async function joinGame(gameId) {
    if (connecting) return; connecting = true; setConnection(false, 'ПОДКЛЮЧАЕМСЯ');
    try {
      let data;
      try { data = await api(`/api/games/${encodeURIComponent(gameId)}/join`, {method:'POST', body:'{}'}); }
      catch (joinError) { data = await api(`/api/games/${encodeURIComponent(gameId)}`); }
      inviteUrl = data.state?.invite_url || ''; gameState = data.state; openGameUrl(gameId); showGame(); renderState(gameState); refreshHintQuota(); connectSocket(gameId);
    } catch (error) { showToast(error.message); setConnection(false, 'НЕ УДАЛОСЬ ПОДКЛЮЧИТЬСЯ'); clearGameUrl(); }
    finally { connecting = false; }
  }
  function openOnlineTimePicker() {
    selectedOnlineTime = settings.time;
    document.querySelectorAll('[data-online-time]').forEach(button => {
      const value = button.dataset.onlineTime === 'any' ? null : Number(button.dataset.onlineTime);
      button.classList.toggle('selected', value === selectedOnlineTime);
    });
    updateOnlineTimeDescription();
    showModal('onlineTimeModal');
  }
  function updateOnlineTimeDescription() {
    const note = $('onlineTimeNote');
    if (!note) return;
    note.textContent = selectedOnlineTime === null
      ? '⚡ Поиск может завершиться быстрее: подойдёт соперник с любым временем. Время партии будет как у найденного игрока; если оба выбрали этот вариант — 10 минут.'
      : `Ищем соперника, который выбрал ${selectedOnlineTime} мин на партию.`;
  }
  function stopQueueTimers() {
    queueRun += 1;
    if (queuePoll) { clearInterval(queuePoll); queuePoll = null; }
    if (queueCountdownTimer) { clearInterval(queueCountdownTimer); queueCountdownTimer = null; }
    queueDeadline = 0;
  }
  function renderQueueCountdown() {
    if (!queueDeadline) return;
    const remaining = Math.max(0, Math.ceil((queueDeadline - Date.now()) / 1000));
    const minutes = Math.floor(remaining / 60);
    const seconds = String(remaining % 60).padStart(2, '0');
    $('queueCountdown').textContent = `${String(minutes).padStart(2, '0')}:${seconds}`;
    if (remaining <= 0) timeoutMatchmaking(queueRun);
  }
  async function timeoutMatchmaking(run) {
    if (run !== queueRun || !queueDeadline) return;
    stopQueueTimers();
    try { await api('/api/matchmaking', {method:'DELETE'}); } catch (_) {}
    hideModal('queueModal');
    showToast('Соперник не найден за 3 минуты. Поиск автоматически отменён.');
  }
  async function startMatchmaking(timeControl = settings.time) {
    if (connecting) return;
    stopQueueTimers();
    const run = queueRun;
    connecting = true;
    $('queueMessage').textContent = timeControl === null
      ? 'Ищем соперника с любым контролем времени.'
      : `Ищем соперника на ${timeControl} мин.`;
    $('queueCountdown').textContent = '03:00';
    queueDeadline = Date.now() + 180000;
    showModal('queueModal');
    queueCountdownTimer = setInterval(() => renderQueueCountdown(), 250);
    renderQueueCountdown();
    try {
      const result = await api('/api/matchmaking', {method:'POST', body:JSON.stringify({time_control:timeControl})});
      if (run !== queueRun) { try { await api('/api/matchmaking', {method:'DELETE'}); } catch (_) {} return; }
      if (!result.waiting && result.game_id) {
        stopQueueTimers(); hideModal('queueModal'); openMatchedGame(result.game_id); return;
      }
      let pollBusy = false;
      queuePoll = setInterval(async () => {
        if (run !== queueRun || pollBusy) return;
        pollBusy = true;
        try {
          const status = await api('/api/matchmaking');
          if (run !== queueRun) return;
          if (status.game_id) {
            stopQueueTimers(); hideModal('queueModal'); openMatchedGame(status.game_id);
          } else if (status.expired || !status.waiting) {
            stopQueueTimers(); hideModal('queueModal');
            showToast('Время ожидания закончилось. Начни новый поиск соперника.');
          }
        } catch (error) {
          if (run === queueRun) { stopQueueTimers(); hideModal('queueModal'); showToast(error.message); }
        } finally { pollBusy = false; }
      }, 1800);
    } catch (error) {
      if (run === queueRun) { stopQueueTimers(); hideModal('queueModal'); showToast(error.message); }
    } finally { connecting = false; }
  }
  async function openMatchedGame(gameId) {
    try { const data = await api(`/api/games/${encodeURIComponent(gameId)}`); gameState = data.state; inviteUrl = data.state.invite_url || ''; openGameUrl(gameId); showGame(); renderState(gameState); refreshHintQuota(); connectSocket(gameId); }
    catch (e) { showToast(e.message); }
  }
  async function cancelMatchmaking() {
    stopQueueTimers();
    try { await api('/api/matchmaking',{method:'DELETE'}); } catch (_) {}
    hideModal('queueModal');
  }
  function connectSocket(gameId) {
    resetNetworkMonitor();
    setNetworkWarning('');
    clearPendingMove(); selectedSquare = null; pendingPromotion = []; $('promotionPanel').hidden = true;
    lastFen = gameState?.fen || '';
    reconnectEnabled = false;
    if (socket) { socket.close(); }
    reconnectEnabled = true;
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const params = new URLSearchParams(); if (telegramInitData()) params.set('init_data', telegramInitData()); else { params.set('dev_id', devUser); if (devName()) params.set('dev_name', devName()); }
    const thisSocket = new WebSocket(`${protocol}//${location.host}/ws/${encodeURIComponent(gameId)}?${params.toString()}`);
    socket = thisSocket;
    thisSocket.addEventListener('open', () => { reconnectAttempts = 0; setConnection(true, 'СОЕДИНЕНИЕ АКТИВНО'); startNetworkMonitor(thisSocket); });
    thisSocket.addEventListener('message', event => {
      let message; try { message = JSON.parse(event.data); } catch (_) { return; }
      if (message.type === 'pong') {
        if (pendingNetworkPingAt) {
          const rtt = performance.now() - pendingNetworkPingAt;
          pendingNetworkPingAt = 0;
          recordNetworkLatency(rtt);
        }
      } else if (message.type === 'state') {
        const previousStatus = gameState?.status;
        const previousGameFen = gameState?.fen || '';
        const newFen = message.state?.fen || '';
        const boardChanged = Boolean(previousGameFen && previousGameFen !== newFen);
        if (pendingMoveUci && newFen && newFen !== previousGameFen) clearPendingMove();
        const capturedPiece = boardChanged ? capturedPieceFromMove(lastFen || previousGameFen, message.state?.last_move) : null;
        if (capturedPiece) animateCapture();
        lastFen = newFen;
        gameState = message.state; inviteUrl = gameState.invite_url || inviteUrl;
        if (boardChanged && document.visibilityState === 'hidden' && gameState.status === 'active' && gameState.turn === gameState.my_color) {
          dispatchNotification('Твой ход в ChessOnline', 'Соперник сделал ход. Возвращайся к партии.');
        }
        if (previousStatus !== 'finished' && gameState.status === 'finished') {
          const outcome = resultText(gameState.result, gameState.my_color);
          dispatchNotification(outcome === 'Победа!' ? 'Победа в ChessOnline!' : outcome === 'Поражение' ? 'Партия завершена' : 'Ничья в ChessOnline', `Партия с ${gameState.players?.[gameState.my_color === 'white' ? 'black' : 'white']?.name || 'соперником'} завершена.`);
        }
        if (boardChanged || (previousStatus && previousStatus !== gameState.status)) { selectedSquare = null; pendingPromotion = []; activeHintMove = null; }
        renderState(gameState);
        renderHintControls();
        if (previousStatus !== 'finished' && gameState.status === 'finished') loadMe();
        if (leaveAfterResign && gameState.status === 'finished') finishLeaveAfterResign();
      } else if (message.type === 'error') {
        const retryFrom = pendingMoveUci ? uciFrom(pendingMoveUci) : '';
        clearPendingMove();
        if (retryFrom && gameState?.status === 'active' && gameState.is_my_turn) {
          const currentPieces = parseFenPieces(gameState.fen);
          selectedSquare = currentPieces[retryFrom] && pieceColor(currentPieces[retryFrom]) === gameState.my_color ? retryFrom : null;
          renderBoard();
        }
        showToast(message.message || 'Ход не принят. Проверь подсвеченные клетки и попробуй ещё раз.');
      }
      else if (message.type === 'reaction') {
        const myPlayerId = gameState?.players?.[gameState.my_color]?.id;
        const isMine = Boolean(message.from_user_id && myPlayerId && message.from_user_id === myPlayerId);
        showReaction(message.emoji, message.from || 'Соперник', isMine);
      }
      else if (message.type === 'rematch_offer') showToast(`${message.from} предлагает реванш! Нажми «Реванш».`);
      else if (message.type === 'rematch_ready') { showToast('Реванш начинается!'); openMatchedGame(message.game_id); }
    });
    thisSocket.addEventListener('close', event => {
      if (socket !== thisSocket) return;
      resetNetworkMonitor();
      setConnection(false, event.code === 4401 ? 'ОТКРОЙ ЧЕРЕЗ TELEGRAM' : 'ПЕРЕПОДКЛЮЧЕНИЕ');
      if (event.code !== 4401 && event.code !== 4403 && event.code !== 4404) setNetworkWarning('offline');
      if (!reconnectEnabled || event.code === 4401 || event.code === 4403 || event.code === 4404 || !gameState || gameState.status === 'finished') return;
      if (reconnectAttempts < 20) { reconnectAttempts += 1; reconnectTimer = setTimeout(() => connectSocket(gameId), Math.min(3000, 800 * reconnectAttempts)); }
    });
    thisSocket.addEventListener('error', () => { setConnection(false, 'ОШИБКА СОЕДИНЕНИЯ'); setNetworkWarning('offline'); });
  }
  function countPieces(fen) { return (fen.split(' ')[0].match(/[prnbqk]/gi) || []).length; }
  function animateCapture() { const wrap = $('boardWrap'); if (!wrap) return; wrap.classList.remove('capture-flash'); void wrap.offsetWidth; wrap.classList.add('capture-flash'); setTimeout(() => wrap.classList.remove('capture-flash'), 500); }
  function animateResult(kind) { const card = $('resultModal')?.querySelector('.result-card'); if (!card) return; card.classList.remove('result-win','result-loss','result-draw'); card.classList.add(`result-${kind}`); }
  function showReaction(emoji, senderName = 'Соперник', isMine = false) {
    const pop = $('reactionPop');
    if (pop) {
      pop.textContent = emoji;
      pop.setAttribute('aria-label', isMine ? `Ты отправил реакцию ${emoji}` : `${senderName} отправил реакцию ${emoji}`);
      pop.hidden = false;
      pop.style.animation = 'none';
      void pop.offsetWidth;
      pop.style.animation = '';
      setTimeout(() => { pop.hidden = true; }, 2800);
    }
    showToast(isMine ? `Ты отправил ${emoji}` : `${senderName} отправил ${emoji}`);
  }
  let captureTrayGameId = '';
  let captureTrayKeys = {};

  function capturedPiecesForPlayer(history, myColor) {
    const board = parseFenPieces('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1');
    const counts = { q: 0, r: 0, b: 0, n: 0, p: 0 };
    for (const move of (Array.isArray(history) ? history : [])) {
      const uci = String(move?.uci || '');
      if (uci.length < 4) continue;
      const from = uci.slice(0, 2), to = uci.slice(2, 4);
      const moving = board[from];
      if (!moving) continue;
      let captureSquare = to;
      let captured = board[to] || null;
      // En passant captures a pawn from the square behind the destination.
      if (!captured && moving.toLowerCase() === 'p' && from[0] !== to[0]) {
        captureSquare = to[0] + from[1];
        captured = board[captureSquare] || null;
      }
      if (captured && captured.toLowerCase() !== 'k' && move.color === myColor) {
        const kind = captured.toLowerCase();
        if (Object.prototype.hasOwnProperty.call(counts, kind)) counts[kind] += 1;
      }
      delete board[from];
      if (captureSquare !== to && captured) delete board[captureSquare];
      const promotion = uci[4]?.toLowerCase();
      board[to] = promotion && ['q','r','b','n'].includes(promotion)
        ? (move.color === 'white' ? promotion.toUpperCase() : promotion)
        : moving;
      // Move the rook after castling so future capture squares remain accurate.
      if (moving.toLowerCase() === 'k' && Math.abs('abcdefgh'.indexOf(to[0]) - 'abcdefgh'.indexOf(from[0])) === 2) {
        const rank = from[1];
        const rookFrom = to[0] === 'g' ? `h${rank}` : `a${rank}`;
        const rookTo = to[0] === 'g' ? `f${rank}` : `d${rank}`;
        if (board[rookFrom]) { board[rookTo] = board[rookFrom]; delete board[rookFrom]; }
      }
    }
    return counts;
  }

  function renderCapturedTray(state) {
    if (!state) return;
    const myColor = state.my_color || 'white';
    const opponentColor = myColor === 'white' ? 'black' : 'white';
    const order = ['q','r','b','n','p'];
    const labels = {q:'ферзь',r:'ладья',b:'слон',n:'конь',p:'пешка'};
    const trays = [
      { tray: $('capturedTray'), items: $('capturedItems'), color: opponentColor, counts: capturedPiecesForPlayer(state.history || [], myColor), keyName: 'mine' },
      { tray: $('opponentCapturedTray'), items: $('opponentCapturedItems'), color: myColor, counts: capturedPiecesForPlayer(state.history || [], opponentColor), keyName: 'opponent' },
    ];
    if (captureTrayGameId !== state.game_id) {
      captureTrayGameId = state.game_id;
      captureTrayKeys = {};
    }
    for (const entry of trays) {
      if (!entry.tray || !entry.items) continue;
      const key = order.map(kind => entry.counts[kind]).join(':');
      if (captureTrayKeys[entry.keyName] !== undefined && captureTrayKeys[entry.keyName] !== key) {
        entry.tray.classList.remove('capture-added');
        void entry.tray.offsetWidth;
        entry.tray.classList.add('capture-added');
        setTimeout(() => entry.tray.classList.remove('capture-added'), 650);
      }
      captureTrayKeys[entry.keyName] = key;
      const fragments = order.filter(kind => entry.counts[kind] > 0).map(kind =>
        `<span class="captured-token" title="${labels[kind]}: ${entry.counts[kind]}"><img src="/assets/pieces/${entry.color}-${kind}.png" alt="${labels[kind]}"><b>×${entry.counts[kind]}</b></span>`
      );
      entry.items.innerHTML = fragments.length ? fragments.join('') : '<span class="captured-empty">Пока ничего не взято</span>';
      const total = order.reduce((sum, kind) => sum + entry.counts[kind], 0);
      entry.tray.setAttribute('aria-label', `${entry.keyName === 'mine' ? 'Твои захваты' : 'Захваты соперника'}: ${total}`);
    }
  }

  function capturedPieceFromMove(previousFen, uci) {
    if (!previousFen || !uci || uci.length < 4) return null;
    const pieces = parseFenPieces(previousFen);
    const from = uci.slice(0,2), to = uci.slice(2,4), moving = pieces[from];
    if (!moving) return null;
    if (pieces[to]) return pieces[to];
    if (moving.toLowerCase() === 'p' && from[0] !== to[0]) return pieces[to[0] + from[1]] || null;
    return null;
  }

  function parseFenPieces(fen) {
    const rows = fen.split(' ')[0].split('/'), pieces = {};
    rows.forEach((row, rowIndex) => { let file = 0; for (const token of row) { if (/^[1-8]$/.test(token)) file += Number(token); else { pieces['abcdefgh'[file] + String(8 - rowIndex)] = token; file += 1; } } });
    return pieces;
  }
  function squareOrder(color) {
    const files = color === 'black' ? 'hgfedcba'.split('') : 'abcdefgh'.split('');
    const ranks = color === 'black' ? ['1','2','3','4','5','6','7','8'] : ['8','7','6','5','4','3','2','1'];
    return ranks.flatMap(rank => files.map(file => file + rank));
  }
  function pieceColor(piece) { return !piece ? null : piece === piece.toUpperCase() ? 'white' : 'black'; }
  function uciFrom(uci) { return uci.slice(0,2); }
  function uciTo(uci) { return uci.slice(2,4); }
  // User-selected chess piece artwork: raster cutouts prepared from the supplied reference image.
  function pieceSvgMarkup(piece) {
    const color = piece === piece.toUpperCase() ? 'white' : 'black';
    const kind = piece.toLowerCase();
    return `<img class="piece-image ${color}-piece-image" src="/assets/pieces/${color}-${kind}.png?v=14.3" alt="" draggable="false">`;
  }

  function initializePiecePreviews() {
    // Include a lowercase black knight; uppercase N would incorrectly render as white.
    const sample = ['K', 'Q', 'n'];
    document.querySelectorAll('[data-piece-preview]').forEach(container => {
      const skin = container.dataset.piecePreview;
      container.dataset.previewSkin = skin;
      container.innerHTML = sample.map(piece => {
        const node = document.createElement('span');
        node.className = 'preview-piece ' + (piece === piece.toUpperCase() ? 'white-piece' : 'black-piece');
        node.innerHTML = pieceSvgMarkup(piece);
        return node.outerHTML;
      }).join('');
    });
  }
  initializePiecePreviews();

  function renderBoardAt(boardElement, fen, color, legalMoves = [], selection = null, lastMove = null, clickable = false, animateMove = false) {
    const pieces = parseFenPieces(fen), squares = squareOrder(color), destinations = new Set(selection ? legalMoves.filter(m => uciFrom(m) === selection).map(uciTo) : []);
    const lastSquares = lastMove ? new Set([uciFrom(lastMove),uciTo(lastMove)]) : new Set();
    boardElement.innerHTML = '';
    squares.forEach(square => {
      const f = 'abcdefgh'.indexOf(square[0]), r = Number(square[1]) - 1;
      const button = document.createElement('button'); button.type = 'button'; button.className = `square ${((f+r)%2===1)?'light':'dark'}`; button.dataset.square = square; button.setAttribute('role','gridcell'); button.setAttribute('aria-label',square);
      if (lastSquares.has(square)) button.classList.add('last-move');
      if (animateMove && lastMove && square === uciTo(lastMove)) button.classList.add('move-landing');
      if (selection === square) button.classList.add('selected');
      if (destinations.has(square)) button.classList.add(pieces[square] ? 'legal-capture' : 'legal-target');
      const piece = pieces[square]; if (piece) { const span = document.createElement('span'); span.className = `piece ${pieceColor(piece)==='white'?'white-piece':'black-piece'}`; span.setAttribute('aria-hidden', 'true'); span.innerHTML = pieceSvgMarkup(piece); button.appendChild(span); }
      if (clickable) button.addEventListener('click', () => onSquareClick(square, pieces));
      boardElement.appendChild(button);
    });
  }
  function renderBoard() {
    if (!gameState) return;
    const color = gameState.my_color || 'white';
    const moveKey = `${gameState.game_id}:${gameState.history?.length || 0}:${gameState.last_move || ''}`;
    const animateMove = Boolean(gameState.last_move && moveKey !== lastAnimatedMoveKey && (gameState.history?.length || 0) > 0);
    if (animateMove) lastAnimatedMoveKey = moveKey;
    renderBoardAt($('chessboard'), gameState.fen, color, gameState.legal_moves || [], selectedSquare, gameState.last_move, true, animateMove);
    if (activeHintMove && activeHintMove.game_id === gameState.game_id && activeHintMove.fen === gameState.fen) {
      const fromSquare = $('chessboard').querySelector(`[data-square="${activeHintMove.uci.slice(0,2)}"]`);
      const toSquare = $('chessboard').querySelector(`[data-square="${activeHintMove.uci.slice(2,4)}"]`);
      fromSquare?.classList.add('hint-square-from');
      toSquare?.classList.add('hint-square-to');
    }
    const files = color === 'black' ? 'hgfedcba'.split('') : 'abcdefgh'.split('');
    const ranks = color === 'black' ? ['1','2','3','4','5','6','7','8'] : ['8','7','6','5','4','3','2','1'];
    $('leftCoords').innerHTML = ranks.map(x=>`<span>${x}</span>`).join(''); $('bottomCoords').innerHTML = files.map(x=>`<span>${x}</span>`).join('');
    $('boardWrap').classList.toggle('board-3d', settings.threeD);
  }
  function clearPendingMove() {
    pendingMoveUci = '';
    if (pendingMoveTimeout) { clearTimeout(pendingMoveTimeout); pendingMoveTimeout = null; }
  }
  function onSquareClick(square, pieces) {
    if (!gameState || gameState.status !== 'active') return;
    if (!gameState.is_my_turn) { showToast('Сейчас ход соперника.'); return; }
    if (pendingPromotion.length || pendingMoveUci) return;
    const piece = pieces[square];
    const legalMoves = gameState.legal_moves || [];
    if (selectedSquare) {
      if (square === selectedSquare) { selectedSquare = null; renderBoard(); return; }
      const candidates = legalMoves.filter(move => uciFrom(move) === selectedSquare && uciTo(move) === square);
      const movingPiece = pieces[selectedSquare];
      const reachesLastRank = movingPiece?.toLowerCase() === 'p' && (square[1] === '1' || square[1] === '8');
      if (reachesLastRank) {
        // Promotion must be an explicit choice. Prefer the server's four legal UCI
        // promotion moves; reconstruct the standard suffixes only as a safe fallback.
        let promotionMoves = candidates.filter(move => move.length === 5 && ['q','r','b','n'].includes(move[4]));
        if (!promotionMoves.length) {
          const fromTo = selectedSquare + square;
          promotionMoves = ['q','r','b','n'].map(piece => fromTo + piece).filter(move => legalMoves.includes(move));
        }
        if (promotionMoves.length) { showPromotion(promotionMoves); return; }
        showToast('Не удалось получить варианты превращения. Обнови позицию и попробуй ещё раз.');
        selectedSquare = null; renderBoard(); return;
      }
      if (candidates.length > 1) { showPromotion(candidates); return; }
      if (candidates.length === 1) { sendMove(candidates[0]); return; }
      if (piece && pieceColor(piece) === gameState.my_color) {
        const selectable = legalMoves.some(move => uciFrom(move) === square);
        if (!selectable) { selectedSquare = null; renderBoard(); showToast('У этой фигуры сейчас нет допустимых ходов.'); return; }
        selectedSquare = square;
      } else selectedSquare = null;
      renderBoard(); return;
    }
    if (piece && pieceColor(piece) === gameState.my_color) {
      const selectable = legalMoves.some(move => uciFrom(move) === square);
      if (!selectable) { showToast('У этой фигуры сейчас нет допустимых ходов.'); return; }
      selectedSquare = square; renderBoard();
    }
  }
  function sendMove(uci) {
    if (pendingMoveUci) return;
    if (!socket || socket.readyState !== WebSocket.OPEN) { showToast('Нет соединения с сервером.'); return; }
    if (!gameState || gameState.status !== 'active' || !gameState.is_my_turn) { showToast('Сейчас нельзя сделать ход. Дождись обновления позиции.'); return; }
    if (!(gameState.legal_moves || []).includes(uci)) { showToast('Этот ход уже недоступен. Выбери фигуру заново.'); selectedSquare = null; pendingPromotion = []; $('promotionPanel').hidden = true; renderBoard(); return; }
    try {
      pendingMoveUci = uci;
      socket.send(JSON.stringify({type:'move',uci}));
      selectedSquare = null; pendingPromotion = []; $('promotionPanel').hidden = true;
      pendingMoveTimeout = setTimeout(() => {
        if (!pendingMoveUci) return;
        clearPendingMove();
        if (gameState?.status === 'active') renderBoard();
        showToast('Сервер не подтвердил ход. Соединение могло задержаться — попробуй ещё раз.');
      }, 7000);
      if (settings.sound) playTone(540,0.07); try { tg?.HapticFeedback?.impactOccurred('light'); } catch (_) {} renderBoard();
    } catch (error) {
      clearPendingMove();
      showToast('Не удалось отправить ход. Проверь соединение и попробуй ещё раз.');
      renderBoard();
    }
  }
  function showPromotion(moves) {
    const names = {q:'Ферзь',r:'Ладья',b:'Слон',n:'Конь'};
    const order = {q:0,r:1,b:2,n:3};
    pendingPromotion = [...moves].filter(move => typeof move === 'string' && move.length === 5 && names[move[4]])
      .sort((a,b) => order[a[4]] - order[b[4]]);
    if (!pendingPromotion.length) {
      showToast('Нет доступных вариантов превращения. Обнови позицию и попробуй ещё раз.');
      return;
    }
    const choices = $('promotionChoices'); choices.innerHTML = '';
    pendingPromotion.forEach(move => {
      const button = document.createElement('button'); button.className='promotion-choice'; button.type='button';
      const promoPiece = gameState?.my_color === 'black' ? move[4] : move[4].toUpperCase();
      const icon = document.createElement('span'); icon.className = `piece ${promoPiece === promoPiece.toUpperCase() ? 'white-piece' : 'black-piece'}`;
      icon.innerHTML = pieceSvgMarkup(promoPiece); button.appendChild(icon);
      const label = document.createElement('span'); label.className = 'promotion-choice-label'; label.textContent = names[move[4]]; button.appendChild(label);
      button.setAttribute('aria-label', `Превратить пешку в ${names[move[4]].toLowerCase()}`);
      button.addEventListener('click',()=>sendMove(move)); choices.appendChild(button);
    });
    $('promotionPanel').hidden = false;
    $('cancelPromotionBtn').onclick = () => {
      pendingPromotion = []; $('promotionPanel').hidden = true; renderBoard();
    };
    $('promotionPanel').setAttribute('aria-label', 'Выбор превращения пешки');
    choices.querySelector('button')?.focus();
  }
  function renderHistory(history) {
    const list = $('movesList'); $('moveCount').textContent = String(history.length); list.innerHTML = '';
    if (!history.length) { list.innerHTML = '<div class="empty-moves">Пока ни одного хода.<br>Начни партию!</div>'; return; }
    const rows = new Map(); history.forEach(move => { if(!rows.has(move.number)) rows.set(move.number,{white:'',black:''}); rows.get(move.number)[move.color]=move.san; });
    rows.forEach((moves, number) => { const row=document.createElement('div');row.className='move-row'; const no=document.createElement('span');no.className='move-number';no.textContent=`${number}.`;const white=document.createElement('span');white.className='move-san';white.textContent=moves.white||'—';const black=document.createElement('span');black.className='move-san';black.textContent=moves.black||'';row.append(no,white,black);list.appendChild(row); });
    list.scrollTop=list.scrollHeight;
  }
  function resultText(result, myColor) {
    if (result === '1/2-1/2') return 'Ничья';
    if (result !== '1-0' && result !== '0-1') return 'Результат не определён';
    const iWon = myColor === 'white' ? result === '1-0' : result === '0-1';
    return iWon ? 'Победа!' : 'Поражение';
  }
  function formatClock(seconds) { const total=Math.max(0,Math.ceil(seconds)); return `${Math.floor(total/60)}:${String(total%60).padStart(2,'0')}`; }
  function renderClocks() {
    if (!gameState) return;
    const elapsed = gameState.status === 'active' && !gameState.is_paused ? (Date.now()-stateReceivedAt)/1000 : 0;
    let white = Number(gameState.white_time), black = Number(gameState.black_time);
    if (gameState.status === 'active') {
      if (gameState.turn === 'white') white=Math.max(0,white-elapsed);
      else if (gameState.mode !== 'arena') black=Math.max(0,black-elapsed);
    }
    const my = gameState.my_color === 'black' ? black : white;
    const opp = gameState.my_color === 'black' ? white : black;
    $('myClock').textContent=formatClock(my);
    $('opponentClock').hidden = gameState.mode === 'arena';
    if (gameState.mode !== 'arena') $('opponentClock').textContent=formatClock(opp);
    $('myClock').classList.toggle('low',my<30);
    $('opponentClock').classList.toggle('low',gameState.mode !== 'arena' && opp<30);
  }
  function renderState(state) {
    if (!state) return; stateReceivedAt=Date.now();
    if (state.status === 'finished' || ['bot','arena'].includes(state.mode)) { resetNetworkMonitor(); setNetworkWarning(''); }
    const myColor=state.my_color||'white', opponentColor=myColor==='white'?'black':'white';
    const opponent=state.players?.[opponentColor], meInGame=state.players?.[myColor], isArena=state.mode==='arena', isBot=['bot','arena'].includes(state.mode);
    const botLevelName = isArena ? (arenaLevelNames[state.level] || 'АРЕНА') : (levelNames[state.level] || 'СРЕДНИЙ');
    $('gameModeLabel').textContent = isArena ? `АРЕНА БОТОВ · УРОВЕНЬ ${state.arena_level || ''}` : isBot ? `ИГРА С БОТОМ · ${botLevelName.toUpperCase()}` : state.mode==='online' ? 'СЛУЧАЙНЫЙ СОПЕРНИК' : 'ОНЛАЙН-ПАРТИЯ';
    $('opponentName').textContent=opponent?.name||(isBot?'Бот':'Ожидаем соперника');
    $('opponentMeta').textContent=isArena?`АРЕНА · ${botLevelName.toUpperCase()} · БЕЗ ТАЙМЕРА`:isBot?`УРОВЕНЬ: ${botLevelName.toUpperCase()}`:(opponent?'СОПЕРНИК · В СЕТИ':'ОЖИДАЕМ ПОДКЛЮЧЕНИЯ...');
    $('myName').textContent=meInGame?.name||currentUserName(); $('myMeta').textContent=myColor==='white'?'БЕЛЫЕ ФИГУРЫ':'ЧЁРНЫЕ ФИГУРЫ';
    $('opponentAvatar').textContent=opponentColor==='white'?'♙':'♟'; $('myAvatar').textContent=myColor==='white'?'♙':'♟';
    $('inviteCard').hidden=!(state.mode==='friend'&&state.waiting_for_opponent&&myColor==='white');
    $('offerDrawBtn').hidden=isBot||state.status!=='active'; $('resignBtn').hidden=state.status!=='active';
    $('promotionPanel').hidden=pendingPromotion.length===0; $('finishedActions').hidden=state.status!=='finished';
    if (state.status==='waiting') {
      $('statusEyebrow').textContent='КОМНАТА СОЗДАНА'; $('gameStatus').textContent='Ждём друга'; $('statusDescription').textContent='Скопируй приглашение и отправь его сопернику. Когда он подключится, партия начнётся.'; $('liveIndicator').style.background='#e7bd72';
    } else if (state.is_paused) {
      $('statusEyebrow').textContent='ПАРТИЯ ПРИОСТАНОВЛЕНА'; $('gameStatus').textContent='Ждём переподключения'; $('statusDescription').textContent='Ходы и часы сохранены. Партия продолжится после возвращения игроков.'; $('liveIndicator').style.background='#e7bd72';
    } else if(state.status==='finished') {
      $('statusEyebrow').textContent='ПАРТИЯ ЗАВЕРШЕНА'; $('gameStatus').textContent=resultText(state.result,myColor); $('gameStatus').closest('.status-card').classList.toggle('victory', resultText(state.result,myColor)==='Победа!'); $('statusDescription').textContent='Партия сохранена. Можно посмотреть повтор или сыграть ещё.'; $('liveIndicator').style.background='#8b98aa';
      $('rematchBtn').textContent=state.rematch_offer_by&&state.rematch_offer_by!==meInGame?.id?'Принять реванш':'↻ Реванш';
    } else {
      $('statusEyebrow').textContent='ПАРТИЯ ИДЁТ'; $('gameStatus').textContent=state.is_my_turn?'Твой ход':`Ход ${opponent?.name||'соперника'}`; $('statusDescription').textContent=state.in_check?'Шах! Защити своего короля.':(state.is_my_turn?'Выбери фигуру, затем клетку для хода.':'Соперник думает над своим ходом.'); $('liveIndicator').style.background='#65d8a0';
    }
    if(state.draw_offer_by&&state.status==='active') { const ownId=meInGame?.id; $('statusDescription').textContent=state.draw_offer_by===ownId?'Ты предложил ничью. Ожидаем ответ соперника.':'Соперник предлагает ничью. Нажми «Ничья», чтобы принять.'; }
    renderBoard(); renderHistory(state.history||[]); renderCapturedTray(state); renderClocks();
    renderHintControls();
    syncExitProtection(state);
    if (state.status === 'finished' && !leaveAfterResign) openResultExperience(state);
  }
  function playTone(frequency,duration) {
    if(!settings.sound) return;
    try { const AudioContext=window.AudioContext||window.webkitAudioContext; if(!AudioContext)return;const ctx=new AudioContext(),osc=ctx.createOscillator(),gain=ctx.createGain();osc.frequency.value=frequency;osc.type='sine';gain.gain.setValueAtTime(.035,ctx.currentTime);gain.gain.exponentialRampToValueAtTime(.001,ctx.currentTime+duration);osc.connect(gain);gain.connect(ctx.destination);osc.start();osc.stop(ctx.currentTime+duration);osc.onended=()=>ctx.close(); } catch (_) {}
  }
  async function copyInvite() {
    if(!inviteUrl){showToast('Ссылка появится после создания комнаты.');return;}
    try { await navigator.clipboard.writeText(inviteUrl); showToast('Ссылка на игру скопирована!'); }
    catch (_) { showToast(inviteUrl); }
  }
  async function shareInvite() {
    if(!inviteUrl)return copyInvite();
    const text='Сыграем в шахматы? Подключайся к моей комнате ChessOnline.';
    if(tg?.openTelegramLink&&inviteUrl.startsWith('https://t.me/')) { try { await copyInvite(); tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(inviteUrl)}&text=${encodeURIComponent(text)}`); return; } catch (_) {} }
    if(navigator.share){try{await navigator.share({title:'ChessOnline',text,url:inviteUrl});return;}catch(_){}}
    await copyInvite();
  }
  function openRematch() { if(socket?.readyState===WebSocket.OPEN) socket.send(JSON.stringify({type:'rematch'})); else showToast('Нет соединения с сервером.'); }

  async function openResultExperience(state) {
    if (!state?.game_id || resultShownGameId === state.game_id) return;
    resultShownGameId = state.game_id;
    const outcome = resultText(state.result, state.my_color || 'white');
    const kind = outcome === 'Победа!' ? 'win' : outcome === 'Поражение' ? 'loss' : outcome === 'Ничья' ? 'draw' : 'unknown';
    const opponentColor = state.my_color === 'white' ? 'black' : 'white';
    const opponent = state.players?.[opponentColor]?.name || (['bot','arena'].includes(state.mode) ? 'Бот' : 'Соперник');
    let delta = 0, rating = me?.rating ?? 1200;
    try {
      const [historyData, profileData] = await Promise.all([api('/api/history'), api('/api/me')]);
      const match = historyData.matches?.find(item => item.match_id === state.game_id);
      delta = Number(match?.rating_delta || 0);
      if (profileData.profile) { me = profileData.profile; rating = me.rating; renderMe(profileData.achievements || []); }
    } catch (_) {}
    const icon = kind === 'win' ? '♛' : kind === 'loss' ? '♞' : kind === 'draw' ? '½' : '⚠';
    const title = kind === 'win' ? 'ПОБЕДА!' : kind === 'loss' ? 'ПОРАЖЕНИЕ' : kind === 'draw' ? 'НИЧЬЯ' : 'ОШИБКА РЕЗУЛЬТАТА';
    const deltaMarkup = state.mode === 'arena' ? (kind === 'win' ? `<span class="rating-delta positive">+${delta} к общему рейтингу</span><span class="rating-after">Твой рейтинг: ${rating} Elo</span><span class="rating-neutral">${arenaLevelNames[state.level] || 'Уровень арены'} · значок в коллекции</span>` : '<span class="rating-neutral">За победу в Арене начисляются очки общего рейтинга.</span>') : state.mode === 'bot' ? '<span class="rating-neutral">Тренировочная партия</span>' : `<span class="rating-before">${rating - delta}</span><b class="rating-delta ${delta > 0 ? 'positive' : delta < 0 ? 'negative' : ''}">${delta > 0 ? '+' : ''}${delta}</b><span class="rating-after">${rating} Elo</span>`;
    $('resultContent').innerHTML = `
      <div class="result-celebration ${kind}"><div class="result-sparkles" aria-hidden="true">✦　✧　✦</div><div class="result-emblem">${icon}</div><span class="eyebrow">CHESSONLINE · РЕЗУЛЬТАТ ПАРТИИ</span><h2>${title}</h2><p>${kind === 'win' ? 'Отличная игра! Ты одержал победу.' : kind === 'loss' ? 'Партия завершена. Каждый матч помогает стать сильнее.' : kind === 'draw' ? 'Соперники сыграли вничью.' : 'Сервер вернул неизвестный результат.'}</p></div>
      <div class="result-opponent">Соперник <strong>${escapeHtml(opponent)}</strong></div>
      <div class="result-rating-row">${deltaMarkup}</div>
      <div class="result-actions"><button type="button" class="gold-button full-button" id="resultRematchBtn">↻ Сыграть ещё</button><button type="button" class="secondary-button full-button" id="resultAnalysisBtn">♛ Анализ партии</button><button type="button" class="secondary-button full-button" id="resultReplayBtn">Посмотреть повтор</button><button type="button" class="text-action" id="resultHomeBtn">В главное меню</button></div>`;
    animateResult(kind);
    showModal('resultModal');
    if (kind === 'win') playTone(740, 0.3); else if (kind === 'loss') playTone(220, 0.28);
    try { tg?.HapticFeedback?.notificationOccurred(kind === 'win' ? 'success' : kind === 'loss' ? 'error' : 'warning'); } catch (_) {}
    $('resultRematchBtn').addEventListener('click', () => { hideModal('resultModal'); openRematch(); });
    $('resultAnalysisBtn').addEventListener('click', () => openAnalysis(state.game_id));
    $('resultReplayBtn').addEventListener('click', () => { hideModal('resultModal'); openReplay(state.game_id); });
    $('resultHomeBtn').addEventListener('click', () => { hideModal('resultModal'); showHome(); clearGameUrl(); });
  }

  async function openAnalysis(matchId, ply = -1) {
    if (!matchId) { showToast('Не удалось определить партию для анализа.'); return; }
    activeAnalysisMatchId = matchId;
    hideModal('resultModal');
    showModal('analysisModal');
    $('analysisSummary').innerHTML = '<div class="analysis-loading">♛ Анализируем позицию…</div>';
    await loadAnalysisPosition(ply);
  }
  async function loadAnalysisPosition(ply) {
    if (!activeAnalysisMatchId) return;
    try {
      const data = await api(`/api/games/${encodeURIComponent(activeAnalysisMatchId)}/analysis?ply=${encodeURIComponent(ply)}`);
      activeAnalysisPly = data.ply;
      $('analysisRange').max = String(Math.max(0, data.moves_count - 1));
      $('analysisRange').value = String(data.ply);
      const viewColor = data.my_color || replayData?.my_color || gameState?.my_color || 'white';
      renderBoardAt($('analysisBoard'), data.fen, viewColor, [], null, data.best_move_uci || data.played_move_uci || null, false);
      $('analysisPositionLabel').textContent = data.played_move_san ? `Ход ${data.ply + 1}: ${data.played_move_san}` : 'Начальная позиция';
      if (!data.best_move_san) {
        $('analysisSummary').innerHTML = '<div class="analysis-result"><strong>Нет доступных ходов</strong><small>Позиция уже завершена.</small></div>';
      } else {
        const classification = data.classification || 'Позиция';
        $('analysisSummary').innerHTML = `<div class="analysis-result"><div><small>ЛУЧШИЙ ХОД</small><strong class="best-move">${escapeHtml(data.best_move_san)}</strong><small>${escapeHtml(data.best_move_uci || '')}</small></div><div><small>ТВОЙ ХОД</small><strong>${escapeHtml(data.played_move_san || '—')}</strong><small>${escapeHtml(classification)}</small></div><div class="analysis-loss"><small>ПОТЕРЯ ОЦЕНКИ</small><strong>${Number(data.centipawn_loss || 0)} cp</strong></div></div><p class="analysis-explanation">${escapeHtml(data.explanation || 'Лучший ход рассчитан встроенным шахматным поиском.')}</p>`;
      }
    } catch (error) {
      $('analysisSummary').innerHTML = `<div class="empty-state">${escapeHtml(error.message)}</div>`;
    }
  }

  // Replay
  async function openReplay(matchId) {
    try {
      const data=await api(`/api/games/${encodeURIComponent(matchId)}/replay`); replayData=data; currentReplayMatchId=matchId;
      replayColor=data.my_color || gameState?.my_color || 'white';
      $('replayRange').max=String(data.positions.length-1); $('replayRange').value='0';
      $('replayMovesList').innerHTML='';
      if(data.history.length){const rows=new Map();data.history.forEach(move=>{if(!rows.has(move.number))rows.set(move.number,{white:'',black:''});rows.get(move.number)[move.color]=move.san;});rows.forEach((moves,num)=>{const row=document.createElement('div');row.className='move-row';row.innerHTML=`<span class="move-number">${num}.</span><span class="move-san">${escapeHtml(moves.white||'—')}</span><span class="move-san">${escapeHtml(moves.black||'')}</span>`;$('replayMovesList').appendChild(row);});}
      showScreen('replay'); renderReplay(0);
    } catch(e) { showToast(e.message); }
  }
  function renderReplay(index) {
    if(!replayData)return;const i=Math.max(0,Math.min(index,replayData.positions.length-1));$('replayRange').value=String(i);
    renderBoardAt($('replayBoard'),replayData.positions[i],replayColor,[],null,null,false);
    const files=replayColor==='black'?'hgfedcba'.split(''):'abcdefgh'.split(''),ranks=replayColor==='black'?['1','2','3','4','5','6','7','8']:['8','7','6','5','4','3','2','1'];
    $('replayLeftCoords').innerHTML=ranks.map(x=>`<span>${x}</span>`).join('');$('replayBottomCoords').innerHTML=files.map(x=>`<span>${x}</span>`).join('');$('replayBoard').parentElement.classList.toggle('board-3d',settings.threeD);
    $('replayCaption').textContent=i===0?'Начальная позиция':`${i}. ${replayData.history[i-1]?.san||''}`;
  }

  // Click bindings and navigation
  document.querySelectorAll('[data-nav]').forEach(button=>button.addEventListener('click',async()=>{
    const nav=button.dataset.nav; if (showScreen(nav) === false) return;
    if(nav==='friends')await loadFriends();if(nav==='leaders')await loadLeaderboard('all');if(nav==='arena')await loadArena();if(nav==='profile'){await loadMe();showScreen('profile');}if(nav==='settings')applySettings();
  }));
  $('brandHome').addEventListener('click',()=>showScreen('home'));
  if (tg?.onEvent) tg.onEvent('backButtonClicked', requestLeaveGame);
  $('openModeSelectorBtn').addEventListener('click',()=>showModal('modeSelectorModal'));
  $('heroPlayBtn').addEventListener('click',openOnlineTimePicker);
  $('homeOnlineBtn').addEventListener('click',openOnlineTimePicker);
  $('homeFriendBtn').addEventListener('click',()=>createGame('friend'));
  $('homeBotBtn').addEventListener('click',()=>showModal('difficultyModal'));
  $('homeArenaBtn').addEventListener('click',openArena);
  $('createFriendBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');createGame('friend');});
  $('openBotBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');showModal('difficultyModal');});
  document.querySelectorAll('.level-option').forEach(button=>button.addEventListener('click',()=>{selectedLevel=button.dataset.level;document.querySelectorAll('.level-option').forEach(x=>x.classList.toggle('selected',x===button));}));
  $('startBotBtn').addEventListener('click',()=>{hideModal('difficultyModal');createGame('bot',selectedLevel);});
  $('playOnlineBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');openOnlineTimePicker();});
  $('cancelQueueBtn').addEventListener('click', () => cancelMatchmaking());
  document.querySelectorAll('[data-online-time]').forEach(button => button.addEventListener('click', () => {
    selectedOnlineTime = button.dataset.onlineTime === 'any' ? null : Number(button.dataset.onlineTime);
    document.querySelectorAll('[data-online-time]').forEach(item => {
      const value = item.dataset.onlineTime === 'any' ? null : Number(item.dataset.onlineTime);
      item.classList.toggle('selected', value === selectedOnlineTime);
    });
    updateOnlineTimeDescription();
  }));
  $('startOnlineSearchBtn').addEventListener('click', () => {
    hideModal('onlineTimeModal');
    startMatchmaking(selectedOnlineTime);
  });
  $('timePills').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{persistSetting('time',Number(button.dataset.time));}));
  $('backHomeBtn').addEventListener('click',requestLeaveGame);
  $('continueGameBtn').addEventListener('click',()=>{pendingExitTarget=null;hideModal('exitGameModal');});
  $('resignAndExitBtn').addEventListener('click',resignAndLeaveGame);
  $('copyInviteBtn').addEventListener('click',copyInvite);$('shareInviteBtn').addEventListener('click',shareInvite);
  $('resignBtn').addEventListener('click',()=>{if(socket?.readyState===WebSocket.OPEN&&confirm('Точно сдаться?'))socket.send(JSON.stringify({type:'resign'}));});
  $('offerDrawBtn').addEventListener('click',()=>{if(!socket||socket.readyState!==WebSocket.OPEN||!gameState)return;const own=gameState.players?.[gameState.my_color];const ownOffer=gameState.draw_offer_by&&gameState.draw_offer_by===own?.id;socket.send(JSON.stringify({type:ownOffer?'offer_draw':gameState.draw_offer_by?'accept_draw':'offer_draw'}));});
  $('rematchBtn').addEventListener('click',openRematch);
  $('replayCurrentBtn').addEventListener('click',()=>{if(gameState?.game_id)openReplay(gameState.game_id);});
  document.querySelectorAll('#reactionBar button').forEach(button=>button.addEventListener('click',()=>{if(socket?.readyState===WebSocket.OPEN)socket.send(JSON.stringify({type:'reaction',emoji:button.dataset.emoji}));}));
  $('hintBtn')?.addEventListener('click', requestHint);
  $('buyHintsBtn')?.addEventListener('click', buyHintPack);
  $('leaderTabs').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{ $('leaderTabs').querySelectorAll('button').forEach(x=>x.classList.toggle('selected',x===button));loadLeaderboard(button.dataset.period).catch(e=>showToast(e.message));}));
  $('searchPlayersBtn').addEventListener('click',()=>searchPlayers().catch(e=>showToast(e.message)));$('playerSearch').addEventListener('keydown',e=>{if(e.key==='Enter')searchPlayers().catch(err=>showToast(err.message));});
  $('openProfileTop').addEventListener('click',async()=>{await loadMe();showScreen('profile');});
  $('editProfileBtn').addEventListener('click',()=>{$('editNameInput').value=me?.name||'';showModal('editProfileModal');});
  $('saveProfileBtn').addEventListener('click',async()=>{const name=$('editNameInput').value.trim();if(name.length<2){showToast('Имя должно содержать минимум два символа.');return;}try{const data=await api('/api/profile',{method:'PATCH',body:JSON.stringify({name})});me=data.profile;if(!telegramInitData())localStorage.setItem('chessonline_dev_name',name);await loadMe();hideModal('editProfileModal');showToast('Имя сохранено.');}catch(e){showToast(e.message);}});
  $('soundToggle').addEventListener('change',e=>persistSetting('sound',e.target.checked));$('threeDToggle').addEventListener('change',e=>persistSetting('threeD',e.target.checked));
  $('boardThemes').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>persistSetting('theme',button.dataset.theme)));
  $('pieceSkins')?.querySelectorAll('[data-skin]').forEach(button=>button.addEventListener('click',()=>persistSetting('pieceSkin',button.dataset.skin)));
  $('pieceColorChoices')?.querySelectorAll('[data-piece-colors]').forEach(button=>button.addEventListener('click',()=>persistSetting('pieceColors',button.dataset.pieceColors)));
  $('cancelInviteBtn').addEventListener('click', cancelInviteAndLeaveGame);
  $('avatarChoices').querySelectorAll('[data-avatar]').forEach(button=>button.addEventListener('click',()=>{
    saveProfileAppearance('avatar','avatar_style',button.dataset.avatar);
  }));
  $('frameChoices').querySelectorAll('[data-frame]').forEach(button=>button.addEventListener('click',()=>{
    saveProfileAppearance('avatarFrame','avatar_frame',button.dataset.frame);
  }));
  $('notificationToggle').addEventListener('change',event=>setNotificationsEnabled(event.target.checked));
  $('closeResultBtn').addEventListener('click',()=>hideModal('resultModal'));
  $('analysisPrev').addEventListener('click',()=>loadAnalysisPosition(Math.max(0,activeAnalysisPly-1)));
  $('analysisNext').addEventListener('click',()=>loadAnalysisPosition(Math.min(Number($('analysisRange').max),activeAnalysisPly+1)));
  $('analysisRange').addEventListener('change',event=>loadAnalysisPosition(Number(event.target.value)));
  $('findBestMoveBtn').addEventListener('click',()=>loadAnalysisPosition(activeAnalysisPly));
  updatePlayerStatusInSettings();
  $('closeReplayBtn').addEventListener('click',()=>{showScreen('profile');});$('replayRange').addEventListener('input',e=>renderReplay(Number(e.target.value)));
  $('replayPrev').addEventListener('click',()=>renderReplay(Number($('replayRange').value)-1));$('replayNext').addEventListener('click',()=>renderReplay(Number($('replayRange').value)+1));

  // Presence heartbeat and periodic UI clock.
  setInterval(()=>api('/api/presence',{method:'POST',body:'{}'}).catch(()=>{}),20000);
  clockTicker=setInterval(renderClocks,250);
  applySettings();
  loadMe();
  const startId=getStartGameId();
  if(startId) joinGame(startId);
  else api('/api/games/active').then(data => { if (data?.game_id) joinGame(data.game_id); }).catch(() => {});
})();
