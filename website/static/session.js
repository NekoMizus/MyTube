import { submitWithApi } from './client.js';

const auth = document.querySelector('form[data-auth]');
if (auth) submitWithApi(auth, fields => ({
  path:'/auth/' + auth.dataset.auth, method:'POST', json:{...Object.fromEntries(fields), device:'MyTube website'},
  next:result => result.restored ? '/settings' : result.pending ? auth.dataset.pending : auth.dataset.next,
  message:result => {
    if (result.restored) return 'Account deletion canceled. Your account is active again.';
    if (result.pending) return 'Request sent. You can sign in once the admin approves your account.';
  }
}));

for (const form of document.querySelectorAll('form[data-logout]')) {
  submitWithApi(form, () => ({path:'/auth/logout', method:'POST', next:'/login', top:true}));
}

for (const form of document.querySelectorAll('form[data-device]')) {
  submitWithApi(form, () => ({
    path:'/me/sessions/' + form.dataset.device, method:'DELETE', message:'Device signed out.'
  }));
}

const password = document.querySelector('#change-password');
if (password) submitWithApi(password, fields => ({
  path:'/me/password', method:'PUT', json:Object.fromEntries(fields), next:'/login', top:true,
  message:'Password changed. Sign in again with your new password.'
}));

const deletion = document.querySelector('#delete-account');
if (deletion) submitWithApi(deletion, fields => {
  const immediate = fields.get('timing') === 'now';
  const days = immediate ? 0 : Number(fields.get('days'));
  if (!immediate && (!Number.isInteger(days) || days < 1)) return;
  return {
    path:'/me', method:'DELETE', json:{days, current:fields.get('current'), confirm:fields.get('confirm')},
    next:'/login', top:true, message:({deadline}) => deadline
      ? 'Deletion scheduled. Sign in before ' + deadline + ' UTC to keep your account.'
      : 'Your account has been permanently deleted.'
  };
});
