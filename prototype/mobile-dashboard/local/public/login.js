/* 本地联调登录页脚本：仅提交本地测试身份，不保存报告内容。 */
(function () {
  'use strict';
  var form = document.getElementById('login-form');
  var msg = document.getElementById('login-msg');
  var btn = document.getElementById('login-btn');

  function show(text) {
    msg.textContent = text;
    msg.hidden = false;
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var username = document.getElementById('username').value.trim();
    var password = document.getElementById('password').value;
    if (!username || !password) { show('请输入本地测试身份与密码。'); return; }
    btn.disabled = true;
    fetch('/api/login', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: username, password: password })
    }).then(function (res) {
      if (res.ok) {
        window.location.replace('/app');
        return null;
      }
      return res.json().catch(function () { return {}; }).then(function () {
        show('登录失败：身份或密码不正确（仅允许本地测试本人身份）。');
        btn.disabled = false;
      });
    }).catch(function () {
      show('登录请求失败：请确认本地服务在本机回环地址运行。');
      btn.disabled = false;
    });
  });
})();
