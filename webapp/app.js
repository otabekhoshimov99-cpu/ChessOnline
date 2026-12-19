(() => {
  'use strict';
  const tg = window.Telegram?.WebApp || null;
  const $ = (id) => document.getElementById(id);
  let pieceSvgSequence = 0;
  const levelNames = { beginner:'Новичок', medium:'Средний', expert:'Эксперт' };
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
    theme: localStorage.getItem('chess_theme') || 'royal',
    time: Number(localStorage.getItem('chess_time') || 10),
    pieceSkin: localStorage.getItem('chess_piece_skin') || 'classic',
    avatar: localStorage.getItem('chess_avatar') || 'auto',
    avatarFrame: localStorage.getItem('chess_avatar_frame') || 'gold',
    notifications: localStorage.getItem('chess_notifications') === 'true',
  };
  let me = null, gameState = null, socket = null, selectedSquare = null, pendingPromotion = [], inviteUrl = '';
  let selectedLevel = 'medium', toastTimer = null, connecting = false, queuePoll = null, clockTicker = null;
  // Prevent duplicate/stale clicks while a move is being confirmed by the server.
  let pendingMoveUci = '', pendingMoveTimeout = null;
  let currentScreen = 'home', replayData = null, currentReplayMatchId = null, replayColor = 'white';
  let pendingExitTarget = null, allowScreenExit = false, leaveAfterResign = false, exitLeaveTimer = null;
  let stateReceivedAt = Date.now(), lastFen = '', reconnectTimer = null, reconnectAttempts = 0, reconnectEnabled = true;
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
    if (name !== 'game' && currentScreen === 'game' && gameState?.status === 'active' && gameState.mode !== 'bot' && !allowScreenExit) {
      pendingExitTarget = name;
      showModal('exitGameModal');
      return false;
    }
    if (allowScreenExit) allowScreenExit = false;
    const screens = ['home','friends','leaders','profile','settings','game','replay'];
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
    const useTelegramPhoto = settings.avatar === 'auto' && Boolean(me.avatar_url);
    const chosenAvatar = avatarMap[settings.avatar] || '♙';
    $('topAvatarFallback').hidden = useTelegramPhoto;
    $('topAvatarFallback').textContent = settings.avatar === 'auto' ? '♙' : chosenAvatar;
    $('topAvatarImage').hidden = !useTelegramPhoto;
    if (useTelegramPhoto) $('topAvatarImage').src = me.avatar_url;
    const profileFallback = $('profileAvatar').querySelector('span');
    profileFallback.hidden = useTelegramPhoto;
    profileFallback.textContent = settings.avatar === 'auto' ? '♙' : chosenAvatar;
    $('profileAvatarImage').hidden = !useTelegramPhoto;
    if (useTelegramPhoto) $('profileAvatarImage').src = me.avatar_url;
    ['topAvatar','profileAvatar'].forEach(id => {
      const el = $(id); el.classList.remove('frame-gold','frame-blue','frame-emerald','frame-crimson','frame-none');
      el.classList.add(`frame-${settings.avatarFrame}`);
    });
    $('avatarChoices')?.querySelectorAll('[data-avatar]').forEach(button => button.classList.toggle('selected', button.dataset.avatar === settings.avatar));
    $('frameChoices')?.querySelectorAll('[data-frame]').forEach(button => button.classList.toggle('selected', button.dataset.frame === settings.avatarFrame));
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
      return `<button class="match-row" data-replay="${escapeHtml(match.match_id)}"><span class="match-result ${cls}">${symbol}</span><span class="match-details"><strong>${escapeHtml(match.opponent_name || 'Соперник')}</strong><small>${match.mode === 'bot' ? 'Компьютер' : 'Онлайн'} · ${new Date(match.created_at * 1000).toLocaleDateString('ru-RU')}</small></span><span class="match-delta ${delta > 0 ? 'positive' : delta < 0 ? 'negative' : ''}">${delta ? `${delta > 0 ? '+' : ''}${delta}` : '—'}</span></button>`;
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
      royal:['#d8c49e','#72563e'], emerald:['#d3d9bd','#55775f'], classic:['#e4e6e9','#65758a'],
      walnut:['#e4c69a','#805334'], slate:['#c8d0d9','#596777'], rose:['#f0d7d9','#986b79'], ice:['#e4f0f7','#6a92ad']
    };
    const palette = boardPalettes[settings.theme] || boardPalettes.royal;
    document.documentElement.style.setProperty('--sq-light', palette[0]);
    document.documentElement.style.setProperty('--sq-dark', palette[1]);
    document.documentElement.dataset.pieceSkin = settings.pieceSkin;
    document.documentElement.dataset.boardTheme = settings.theme;
    $('soundToggle').checked = settings.sound; $('threeDToggle').checked = settings.threeD;
    $('notificationToggle').checked = settings.notifications;
    $('notificationHelp').textContent = ('Notification' in window) ? 'Показывать системные уведомления, когда приложение свернуто' : 'Этот браузер не поддерживает системные уведомления';
    $('notificationToggle').disabled = !('Notification' in window);
    document.querySelectorAll('.theme-option').forEach(button => button.classList.toggle('selected', button.dataset.theme === settings.theme));
    $('pieceSkins')?.querySelectorAll('[data-skin]').forEach(button => button.classList.toggle('selected', button.dataset.skin === settings.pieceSkin));
    $('timePills').querySelectorAll('button').forEach(button => button.classList.toggle('selected', Number(button.dataset.time) === settings.time));
    $('boardWrap')?.classList.toggle('board-3d', settings.threeD);
    $('replayBoard')?.parentElement?.classList.toggle('board-3d', settings.threeD);
    applyProfileAppearance();
  }
  function persistSetting(key, value) {
    settings[key] = value;
    const storageKey = key === 'threeD' ? '3d' : key === 'pieceSkin' ? 'piece_skin' : key === 'avatarFrame' ? 'avatar_frame' : key;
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
    const protect = Boolean(state && state.status === 'active' && state.mode !== 'bot');
    try {
      if (protect) tg.enableClosingConfirmation?.();
      else tg.disableClosingConfirmation?.();
    } catch (_) {}
    try {
      if (protect && currentScreen === 'game') tg.BackButton?.show?.();
      else tg.BackButton?.hide?.();
    } catch (_) {}
  }

  function requestLeaveGame() {
    if (currentScreen !== 'game') return showScreen('home');
    if (gameState?.status === 'active' && gameState.mode !== 'bot') {
      pendingExitTarget = 'home';
      showModal('exitGameModal');
      return;
    }
    showHome();
    clearGameUrl();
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
  function showHome() { showScreen('home'); selectedSquare = null; pendingPromotion = []; clearPendingMove(); reconnectEnabled = false; if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; } if (socket) { socket.close(); socket = null; } }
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
  async function createGame(mode, level = 'medium') {
    if (connecting) return; connecting = true; setConnection(false, 'СОЗДАЁМ ПАРТИЮ');
    try {
      const data = await api('/api/games', {method:'POST', body:JSON.stringify({mode, level, time_control:settings.time})});
      inviteUrl = data.invite_url || ''; gameState = data.state; openGameUrl(data.game_id); showGame(); renderState(gameState); connectSocket(data.game_id); return data;
    } catch (error) { showToast(error.message); setConnection(false, 'НЕ УДАЛОСЬ ПОДКЛЮЧИТЬСЯ'); }
    finally { connecting = false; }
  }
  async function joinGame(gameId) {
    if (connecting) return; connecting = true; setConnection(false, 'ПОДКЛЮЧАЕМСЯ');
    try {
      let data;
      try { data = await api(`/api/games/${encodeURIComponent(gameId)}/join`, {method:'POST', body:'{}'}); }
      catch (joinError) { data = await api(`/api/games/${encodeURIComponent(gameId)}`); }
      inviteUrl = data.state?.invite_url || ''; gameState = data.state; openGameUrl(gameId); showGame(); renderState(gameState); connectSocket(gameId);
    } catch (error) { showToast(error.message); setConnection(false, 'НЕ УДАЛОСЬ ПОДКЛЮЧИТЬСЯ'); clearGameUrl(); }
    finally { connecting = false; }
  }
  async function startMatchmaking() {
    if (connecting) return; showModal('queueModal'); connecting = true;
    try {
      const result = await api('/api/matchmaking',{method:'POST',body:JSON.stringify({time_control:settings.time})});
      if (!result.waiting && result.game_id) { hideModal('queueModal'); openMatchedGame(result.game_id); return; }
      queuePoll = setInterval(async () => {
        try { const status = await api('/api/matchmaking'); if (!status.waiting && status.game_id) { clearInterval(queuePoll); queuePoll = null; hideModal('queueModal'); openMatchedGame(status.game_id); } }
        catch (e) { clearInterval(queuePoll); queuePoll = null; hideModal('queueModal'); showToast(e.message); }
      }, 1800);
    } catch (e) { hideModal('queueModal'); showToast(e.message); }
    finally { connecting = false; }
  }
  async function openMatchedGame(gameId) {
    try { const data = await api(`/api/games/${encodeURIComponent(gameId)}`); gameState = data.state; inviteUrl = data.state.invite_url || ''; openGameUrl(gameId); showGame(); renderState(gameState); connectSocket(gameId); }
    catch (e) { showToast(e.message); }
  }
  async function cancelMatchmaking() {
    if (queuePoll) { clearInterval(queuePoll); queuePoll = null; }
    try { await api('/api/matchmaking',{method:'DELETE'}); } catch (_) {}
    hideModal('queueModal');
  }
  function connectSocket(gameId) {
    clearPendingMove(); selectedSquare = null; pendingPromotion = [];
    lastFen = gameState?.fen || '';
    reconnectEnabled = false;
    if (socket) { socket.close(); }
    reconnectEnabled = true;
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const params = new URLSearchParams(); if (telegramInitData()) params.set('init_data', telegramInitData()); else { params.set('dev_id', devUser); if (devName()) params.set('dev_name', devName()); }
    const thisSocket = new WebSocket(`${protocol}//${location.host}/ws/${encodeURIComponent(gameId)}?${params.toString()}`);
    socket = thisSocket;
    thisSocket.addEventListener('open', () => { reconnectAttempts = 0; setConnection(true, 'СОЕДИНЕНИЕ АКТИВНО'); });
    thisSocket.addEventListener('message', event => {
      let message; try { message = JSON.parse(event.data); } catch (_) { return; }
      if (message.type === 'state') {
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
        if (boardChanged || (previousStatus && previousStatus !== gameState.status)) { selectedSquare = null; pendingPromotion = []; }
        renderState(gameState);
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
      setConnection(false, event.code === 4401 ? 'ОТКРОЙ ЧЕРЕЗ TELEGRAM' : 'ПЕРЕПОДКЛЮЧЕНИЕ');
      if (!reconnectEnabled || event.code === 4401 || event.code === 4403 || event.code === 4404 || !gameState || gameState.status === 'finished') return;
      if (reconnectAttempts < 20) { reconnectAttempts += 1; reconnectTimer = setTimeout(() => connectSocket(gameId), Math.min(3000, 800 * reconnectAttempts)); }
    });
    thisSocket.addEventListener('error', () => setConnection(false, 'ОШИБКА СОЕДИНЕНИЯ'));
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
      setTimeout(() => { pop.hidden = true; }, 1350);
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
    return `<img class="piece-image" src="/assets/pieces/${color}-${kind}.png" alt="" draggable="false">`;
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
    pendingPromotion = moves; const choices = $('promotionChoices'); choices.innerHTML = '';
    moves.forEach(move => {
      const button = document.createElement('button'); button.className='promotion-choice'; button.type='button';
      const promoPiece = gameState?.my_color === 'black' ? move[4] : move[4].toUpperCase();
      const icon = document.createElement('span'); icon.className = `piece ${promoPiece === promoPiece.toUpperCase() ? 'white-piece' : 'black-piece'}`;
      icon.innerHTML = pieceSvgMarkup(promoPiece); button.appendChild(icon);
      button.setAttribute('aria-label', `Превратить пешку в ${({q:'ферзя',r:'ладью',b:'слона',n:'коня'})[move[4]] || 'фигуру'}`);
      button.addEventListener('click',()=>sendMove(move)); choices.appendChild(button);
    });
    $('promotionPanel').hidden = false;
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
    const iWon = myColor === 'white' ? result === '1-0' : result === '0-1';
    return iWon ? 'Победа!' : 'Поражение';
  }
  function formatClock(seconds) { const total=Math.max(0,Math.ceil(seconds)); return `${Math.floor(total/60)}:${String(total%60).padStart(2,'0')}`; }
  function renderClocks() {
    if (!gameState) return;
    const elapsed = gameState.status === 'active' ? (Date.now()-stateReceivedAt)/1000 : 0;
    let white = Number(gameState.white_time), black = Number(gameState.black_time);
    if (gameState.status === 'active') { if (gameState.turn === 'white') white=Math.max(0,white-elapsed); else black=Math.max(0,black-elapsed); }
    const my = gameState.my_color === 'black' ? black : white, opp = gameState.my_color === 'black' ? white : black;
    $('myClock').textContent=formatClock(my); $('opponentClock').textContent=formatClock(opp);
    $('myClock').classList.toggle('low',my<30); $('opponentClock').classList.toggle('low',opp<30);
  }
  function renderState(state) {
    if (!state) return; stateReceivedAt=Date.now();
    const myColor=state.my_color||'white', opponentColor=myColor==='white'?'black':'white';
    const opponent=state.players?.[opponentColor], meInGame=state.players?.[myColor], isBot=state.mode==='bot';
    $('gameModeLabel').textContent = isBot ? `ИГРА С КОМПЬЮТЕРОМ · ${(levelNames[state.level]||'СРЕДНИЙ').toUpperCase()}` : state.mode==='online' ? 'СЛУЧАЙНЫЙ СОПЕРНИК' : 'ОНЛАЙН-ПАРТИЯ';
    $('opponentName').textContent=opponent?.name||(isBot?'Компьютер':'Ожидаем соперника');
    $('opponentMeta').textContent=isBot?`УРОВЕНЬ: ${(levelNames[state.level]||'СРЕДНИЙ').toUpperCase()}`:(opponent?'СОПЕРНИК · В СЕТИ':'ОЖИДАЕМ ПОДКЛЮЧЕНИЯ...');
    $('myName').textContent=meInGame?.name||currentUserName(); $('myMeta').textContent=myColor==='white'?'БЕЛЫЕ ФИГУРЫ':'ЧЁРНЫЕ ФИГУРЫ';
    $('opponentAvatar').textContent=opponentColor==='white'?'♙':'♟'; $('myAvatar').textContent=myColor==='white'?'♙':'♟';
    $('inviteCard').hidden=!(state.mode==='friend'&&state.waiting_for_opponent&&myColor==='white');
    $('offerDrawBtn').hidden=isBot||state.status!=='active'; $('resignBtn').hidden=state.status!=='active';
    $('promotionPanel').hidden=pendingPromotion.length===0; $('finishedActions').hidden=state.status!=='finished';
    if (state.status==='waiting') {
      $('statusEyebrow').textContent='КОМНАТА СОЗДАНА'; $('gameStatus').textContent='Ждём друга'; $('statusDescription').textContent='Скопируй приглашение и отправь его сопернику. Когда он подключится, партия начнётся.'; $('liveIndicator').style.background='#e7bd72';
    } else if(state.status==='finished') {
      $('statusEyebrow').textContent='ПАРТИЯ ЗАВЕРШЕНА'; $('gameStatus').textContent=resultText(state.result,myColor); $('gameStatus').closest('.status-card').classList.toggle('victory', resultText(state.result,myColor)==='Победа!'); $('statusDescription').textContent='Партия сохранена. Можно посмотреть повтор или сыграть ещё.'; $('liveIndicator').style.background='#8b98aa';
      $('rematchBtn').textContent=state.rematch_offer_by&&state.rematch_offer_by!==meInGame?.id?'Принять реванш':'↻ Реванш';
    } else {
      $('statusEyebrow').textContent='ПАРТИЯ ИДЁТ'; $('gameStatus').textContent=state.is_my_turn?'Твой ход':`Ход ${opponent?.name||'соперника'}`; $('statusDescription').textContent=state.in_check?'Шах! Защити своего короля.':(state.is_my_turn?'Выбери фигуру, затем клетку для хода.':'Соперник думает над своим ходом.'); $('liveIndicator').style.background='#65d8a0';
    }
    if(state.draw_offer_by&&state.status==='active') { const ownId=meInGame?.id; $('statusDescription').textContent=state.draw_offer_by===ownId?'Ты предложил ничью. Ожидаем ответ соперника.':'Соперник предлагает ничью. Нажми «Ничья», чтобы принять.'; }
    renderBoard(); renderHistory(state.history||[]); renderCapturedTray(state); renderClocks();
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
    const kind = outcome === 'Победа!' ? 'win' : outcome === 'Поражение' ? 'loss' : 'draw';
    const opponentColor = state.my_color === 'white' ? 'black' : 'white';
    const opponent = state.players?.[opponentColor]?.name || (state.mode === 'bot' ? 'Компьютер' : 'Соперник');
    let delta = 0, rating = me?.rating ?? 1200;
    try {
      const [historyData, profileData] = await Promise.all([api('/api/history'), api('/api/me')]);
      const match = historyData.matches?.find(item => item.match_id === state.game_id);
      delta = Number(match?.rating_delta || 0);
      if (profileData.profile) { me = profileData.profile; rating = me.rating; renderMe(profileData.achievements || []); }
    } catch (_) {}
    const icon = kind === 'win' ? '♛' : kind === 'loss' ? '♞' : '½';
    const title = kind === 'win' ? 'ПОБЕДА!' : kind === 'loss' ? 'ПОРАЖЕНИЕ' : 'НИЧЬЯ';
    const deltaMarkup = state.mode === 'bot' ? '<span class="rating-neutral">Тренировочная партия</span>' : `<span class="rating-before">${rating - delta}</span><b class="rating-delta ${delta > 0 ? 'positive' : delta < 0 ? 'negative' : ''}">${delta > 0 ? '+' : ''}${delta}</b><span class="rating-after">${rating} Elo</span>`;
    $('resultContent').innerHTML = `
      <div class="result-celebration ${kind}"><div class="result-sparkles" aria-hidden="true">✦　✧　✦</div><div class="result-emblem">${icon}</div><span class="eyebrow">CHESSONLINE · РЕЗУЛЬТАТ ПАРТИИ</span><h2>${title}</h2><p>${kind === 'win' ? 'Отличная игра! Ты одержал победу.' : kind === 'loss' ? 'Партия завершена. Каждый матч помогает стать сильнее.' : 'Соперники сыграли вничью.'}</p></div>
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
    if(nav==='friends')await loadFriends();if(nav==='leaders')await loadLeaderboard('all');if(nav==='profile'){await loadMe();showScreen('profile');}if(nav==='settings')applySettings();
  }));
  $('brandHome').addEventListener('click',()=>showScreen('home'));
  if (tg?.onEvent) tg.onEvent('backButtonClicked', requestLeaveGame);
  $('openModeSelectorBtn').addEventListener('click',()=>showModal('modeSelectorModal'));
  $('heroPlayBtn').addEventListener('click',startMatchmaking);
  $('homeOnlineBtn').addEventListener('click',startMatchmaking);
  $('homeFriendBtn').addEventListener('click',()=>createGame('friend'));
  $('homeBotBtn').addEventListener('click',()=>showModal('difficultyModal'));
  $('createFriendBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');createGame('friend');});
  $('openBotBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');showModal('difficultyModal');});
  document.querySelectorAll('.level-option').forEach(button=>button.addEventListener('click',()=>{selectedLevel=button.dataset.level;document.querySelectorAll('.level-option').forEach(x=>x.classList.toggle('selected',x===button));}));
  $('startBotBtn').addEventListener('click',()=>{hideModal('difficultyModal');createGame('bot',selectedLevel);});
  $('playOnlineBtn').addEventListener('click',()=>{hideModal('modeSelectorModal');startMatchmaking();});
  $('cancelQueueBtn').addEventListener('click',cancelMatchmaking);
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
  $('leaderTabs').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{ $('leaderTabs').querySelectorAll('button').forEach(x=>x.classList.toggle('selected',x===button));loadLeaderboard(button.dataset.period).catch(e=>showToast(e.message));}));
  $('searchPlayersBtn').addEventListener('click',()=>searchPlayers().catch(e=>showToast(e.message)));$('playerSearch').addEventListener('keydown',e=>{if(e.key==='Enter')searchPlayers().catch(err=>showToast(err.message));});
  $('openProfileTop').addEventListener('click',async()=>{await loadMe();showScreen('profile');});
  $('editProfileBtn').addEventListener('click',()=>{$('editNameInput').value=me?.name||'';showModal('editProfileModal');});
  $('saveProfileBtn').addEventListener('click',async()=>{const name=$('editNameInput').value.trim();if(name.length<2){showToast('Имя должно содержать минимум два символа.');return;}try{const data=await api('/api/profile',{method:'PATCH',body:JSON.stringify({name})});me=data.profile;if(!telegramInitData())localStorage.setItem('chessonline_dev_name',name);await loadMe();hideModal('editProfileModal');showToast('Имя сохранено.');}catch(e){showToast(e.message);}});
  $('soundToggle').addEventListener('change',e=>persistSetting('sound',e.target.checked));$('threeDToggle').addEventListener('change',e=>persistSetting('threeD',e.target.checked));
  $('boardThemes').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>persistSetting('theme',button.dataset.theme)));
  $('pieceSkins').querySelectorAll('[data-skin]').forEach(button=>button.addEventListener('click',()=>persistSetting('pieceSkin',button.dataset.skin)));
  $('avatarChoices').querySelectorAll('[data-avatar]').forEach(button=>button.addEventListener('click',async()=>{
    const value=button.dataset.avatar; persistSetting('avatar',value);
    try { const data=await api('/api/profile',{method:'PATCH',body:JSON.stringify({avatar_style:value})}); me=data.profile; applyProfileAppearance(); showToast('Аватар сохранён.'); }
    catch(e){showToast(e.message);}
  }));
  $('frameChoices').querySelectorAll('[data-frame]').forEach(button=>button.addEventListener('click',async()=>{
    const value=button.dataset.frame; persistSetting('avatarFrame',value);
    try { const data=await api('/api/profile',{method:'PATCH',body:JSON.stringify({avatar_frame:value})}); me=data.profile; applyProfileAppearance(); showToast('Рамка профиля сохранена.'); }
    catch(e){showToast(e.message);}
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
  const startId=getStartGameId(); if(startId)joinGame(startId);
})();
