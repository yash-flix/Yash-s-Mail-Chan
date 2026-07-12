/**
 * app.js
 * ======
 * Frontend logic: login/session handling + chat UI.
 * No build step, no framework - plain fetch() calls to the FastAPI backend.
 */

const loginScreen = document.getElementById('login-screen');
const appScreen = document.getElementById('app');
const loginForm = document.getElementById('login-form');
const loginError = document.getElementById('login-error');
const passwordInput = document.getElementById('password-input');

const sidebarTitleEl = document.getElementById('sidebar-title');
const chatTitleEl = document.getElementById('chat-title');
const displayNameEl = document.getElementById('display-name');
const displayEmailEl = document.getElementById('display-email');
const profileAvatarEl = document.getElementById('profile-avatar');
const logoutBtn = document.getElementById('logout-btn');

const messagesEl = document.getElementById('messages');
const inputEl = document.getElementById('chat-input');
const sendBtn = document.getElementById('send-btn');

// ---------------------------------------------------------------------------
// Session handling
// ---------------------------------------------------------------------------
async function checkSession() {
  const res = await fetch('/api/session');
  const data = await res.json();
  if (data.authenticated) {
    showApp(data);
  } else {
    showLogin();
  }
}

function showLogin() {
  loginScreen.classList.remove('hidden');
  appScreen.classList.add('hidden');
  passwordInput.value = '';
  passwordInput.focus();
}

function showApp(data) {
  loginScreen.classList.add('hidden');
  appScreen.classList.remove('hidden');

  const name = data.display_name || 'You';
  const firstName = name.split(' ')[0];

  displayNameEl.textContent = name;
  displayEmailEl.textContent = data.display_email || '';
  profileAvatarEl.textContent = name.charAt(0).toUpperCase();
  sidebarTitleEl.textContent = `${firstName}'s Mail-chan`;
  chatTitleEl.textContent = `${firstName}'s Mail-chan`;

  inputEl.focus();
}

loginForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  loginError.textContent = '';

  const res = await fetch('/api/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: passwordInput.value }),
  });

  if (res.ok) {
    const data = await res.json();
    showApp(data);
  } else {
    loginError.textContent = 'Incorrect password. Try again.';
  }
});

logoutBtn.addEventListener('click', async () => {
  await fetch('/api/logout', { method: 'POST' });
  messagesEl.innerHTML = `
    <div class="bubble-row assistant">
      <div class="avatar assistant">💬</div>
      <div class="bubble">Hi! 👋<br/>Ask me anything about your emails or try one of the suggestions.</div>
    </div>`;
  showLogin();
});

// ---------------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------------
function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

function addBubble(role, innerHtml) {
  const row = document.createElement('div');
  row.className = `bubble-row ${role}`;
  row.innerHTML = `
    <div class="avatar ${role}">${role === 'user' ? '👤' : '💬'}</div>
    <div class="bubble">${innerHtml}</div>
  `;
  messagesEl.appendChild(row);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return row;
}

async function sendMessage(rawText) {
  const text = rawText.trim();
  if (!text) return;

  addBubble('user', escapeHtml(text));
  inputEl.value = '';

  const thinkingRow = addBubble('assistant', '<span class="typing">Thinking</span>');

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text }),
    });

    if (res.status === 401) {
      thinkingRow.remove();
      showLogin();
      return;
    }

    const data = await res.json();
    thinkingRow.querySelector('.bubble').innerHTML = marked.parse(data.response || '(empty response)');
    messagesEl.scrollTop = messagesEl.scrollHeight;
  } catch (err) {
    thinkingRow.querySelector('.bubble').innerHTML =
      'Something went wrong reaching the agent. Check the backend terminal for errors.';
  }
}

sendBtn.addEventListener('click', () => sendMessage(inputEl.value));

inputEl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage(inputEl.value);
  }
});

document.querySelectorAll('.suggestion-card').forEach((card) => {
  card.addEventListener('click', () => {
    if (card.dataset.mode === 'fill') {
      // Template needs editing (recipient/description) - fill the box, don't send yet
      inputEl.value = card.dataset.query;
      inputEl.focus();
      inputEl.setSelectionRange(0, inputEl.value.length);
    } else {
      sendMessage(card.dataset.query);
    }
  });
});

// ---------------------------------------------------------------------------
checkSession();
