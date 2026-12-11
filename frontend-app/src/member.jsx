import React, { useEffect, useState } from 'react';
import { Bookmark, Bell, FileText, UserRound, X } from 'lucide-react';

const dataOf = (r) => r?.data?.data ?? r?.data;
const listOf = (r) => dataOf(r)?.items ?? [];

export function MemberWorkspace({ api, onClose, notify, openThread, initialTab = 'profile' }) {
  const [tab, setTab] = useState(initialTab);
  const [profile, setProfile] = useState(null);
  const [rows, setRows] = useState([]);
  const [preferences, setPreferences] = useState({ in_app_enabled: true, email_enabled: false });
  const [emailOtp, setEmailOtp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [nextCursor, setNextCursor] = useState(null);
  const [loadError, setLoadError] = useState('');

  async function load(next = tab, cursor = null, append = false) {
    setBusy(true); setLoadError(''); setNextCursor(null);
    const saveRows = (r) => { const incoming = listOf(r); setRows((old) => append ? [...old, ...incoming] : incoming); setNextCursor(dataOf(r)?.next_cursor || null); };
    if (next === 'profile') {
      const r = await api.getProfile();
      if (r.ok) setProfile(dataOf(r)); else { setLoadError(r.error?.message || 'Không tải được hồ sơ.'); notify(r.error?.message || 'Không tải được hồ sơ.'); }
      const pref = await api.getNotificationPreferences();
      if (pref.ok) setPreferences(dataOf(pref));
    } else if (next === 'saved') {
      const r = await api.getBookmarks(20, cursor);
      if (r.ok) saveRows(r); else notify(r.error.message);
    } else if (next === 'notifications') {
      const [r, count, pref] = await Promise.all([
        api.getNotifications(20, cursor),
        api.getUnreadNotificationCount(),
        api.getNotificationPreferences(),
      ]);
      if (r.ok) saveRows(r); else notify(r.error.message);
      setPreferences((p) => ({
        ...p,
        ...(pref.ok ? dataOf(pref) : {}),
        ...(count.ok ? { unread_count: dataOf(count)?.unread_count || 0 } : {}),
      }));
    } else if (next === 'reports') {
      const r = await api.getOwnReports(20, cursor);
      if (r.ok) saveRows(r); else notify(r.error.message);
    }
    setBusy(false);
  }
  useEffect(() => { load(tab); }, [tab]);
  useEffect(() => {
    if (tab !== 'notifications') return undefined;
    const timer = window.setInterval(() => load('notifications'), 5000);
    return () => window.clearInterval(timer);
  }, [tab]);

  async function submit(event, action) {
    event.preventDefault(); setBusy(true);
    const form = new FormData(event.currentTarget);
    let r;
    if (action === 'profile') r = await api.updateProfile({ display_name: form.get('display_name'), bio: form.get('bio') });
    if (action === 'password') r = await api.changePassword(form.get('current_password'), form.get('new_password'));
    if (action === 'email') { r = await api.requestEmailChange(form.get('new_email'), form.get('password')); if (r.ok) setEmailOtp(true); }
    if (action === 'verify-email') { r = await api.verifyEmailChange(form.get('otp')); if (r.ok) setEmailOtp(false); }
    if (r?.ok) { notify('Đã cập nhật thành công.'); await load('profile'); }
    else if (r) notify(r.error?.message || 'Không thể hoàn tất thao tác.');
    setBusy(false);
  }

  async function uploadAvatar(file) {
    if (!file) return;
    setBusy(true);
    const uploaded = await api.uploadImage(file);
    const image = dataOf(uploaded);
    const saved = uploaded.ok ? await api.setAvatar(image?.id) : uploaded;
    notify(saved.ok ? 'Đã cập nhật ảnh đại diện.' : saved.error?.message || 'Tải ảnh thất bại.');
    await load('profile'); setBusy(false);
  }

  const tabs = [
    ['profile', <UserRound size={16}/>, 'Hồ sơ & bảo mật'],
    ['saved', <Bookmark size={16}/>, 'Bài đã lưu'],
    ['notifications', <Bell size={16}/>, `Thông báo${preferences.unread_count ? ` (${preferences.unread_count})` : ''}`],
    ['reports', <FileText size={16}/>, 'Báo cáo của tôi'],
  ];
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="composer-modal workspace-modal">
    <div className="composer-head"><div><div className="eyebrow muted-eyebrow">TÀI KHOẢN THÀNH VIÊN</div><h2>Không gian của tôi</h2></div><button className="modal-close" onClick={onClose}><X size={19}/></button></div>
    <div className="workspace-tabs">{tabs.map(([key, icon, label]) => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{icon}{label}</button>)}</div>
    <div className="workspace-content">{busy && <p className="muted">Đang tải...</p>}{tab === 'profile' && !profile && !busy && <div className="empty-panel"><h3>Không tải được hồ sơ</h3><p>{loadError || 'Hãy thử lại sau khi đăng nhập lại.'}</p><button className="button button-primary button-small" onClick={() => load('profile')}>Thử lại</button></div>}
      {tab === 'profile' && profile && <div className="workspace-grid">
        <form className="composer-form" onSubmit={(e) => submit(e, 'profile')}><h3>Thông tin hồ sơ</h3><div className="profile-avatar-preview"><img src={profile.avatar_url || '/default-avatar.svg'} alt="Ảnh đại diện" onError={(e) => { e.currentTarget.onerror = null; e.currentTarget.src = '/default-avatar.svg'; }}/><span>{profile.display_name || profile.username}</span></div><label>Tên hiển thị<input name="display_name" maxLength="50" defaultValue={profile.display_name || ''}/></label><label>Giới thiệu<textarea name="bio" maxLength="200" rows="3" defaultValue={profile.bio || ''}/></label><label>Email hiện tại<input value={profile.email} readOnly/></label><div className="composer-footer"><label className="upload-control">Ảnh đại diện<input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => { uploadAvatar(e.target.files?.[0]); e.target.value = ''; }}/></label>{profile.avatar_url && <button type="button" className="text-button" onClick={async () => { const r = await api.deleteAvatar(); notify(r.ok ? 'Đã xóa ảnh đại diện.' : r.error.message); await load('profile'); }}>Xóa ảnh</button>}<button className="button button-primary button-small" disabled={busy}>Lưu hồ sơ</button></div></form>
        <div className="security-stack"><form className="composer-form" onSubmit={(e) => emailOtp ? submit(e, 'verify-email') : submit(e, 'email')}><h3>Đổi email</h3>{emailOtp ? <><label>Mã OTP<input name="otp" pattern="[0-9]{6}" required/></label><button type="button" className="button button-small" onClick={async () => { const r = await api.resendEmailChangeOtp(); notify(r.ok ? 'Đã gửi lại mã.' : r.error.message); }}>Gửi lại mã</button><button className="button button-primary button-small">Xác minh email</button></> : <><label>Email mới<input type="email" name="new_email" required/></label><label>Mật khẩu hiện tại<input type="password" name="password" required/></label><button className="button button-primary button-small" disabled={busy}>Gửi mã xác minh</button></>}</form><form className="composer-form" onSubmit={(e) => submit(e, 'password')}><h3>Đổi mật khẩu</h3><label>Mật khẩu hiện tại<input type="password" name="current_password" required/></label><label>Mật khẩu mới<input type="password" name="new_password" minLength="8" required/></label><button className="button button-primary button-small" disabled={busy}>Cập nhật mật khẩu</button></form></div>
      </div>}
      {tab === 'saved' && <Rows rows={rows} empty="Bạn chưa lưu bài viết nào." onOpen={openThread} onRemove={async (id) => { const r = await api.unbookmarkThread(id); notify(r.ok ? 'Đã bỏ lưu bài viết.' : r.error.message); load('saved'); }} />}
      {tab === 'notifications' && <><div className="workspace-toolbar"><span>{preferences.unread_count || 0} chưa đọc</span><button className="button button-small" onClick={async () => { const r = await api.markAllNotificationsRead(); notify(r.ok ? 'Đã đánh dấu tất cả là đã đọc.' : r.error.message); load('notifications'); }}>Đánh dấu tất cả đã đọc</button></div><Rows rows={rows} empty="Chưa có thông báo." onRead={async (id) => { const r = await api.markNotificationRead(id); notify(r.ok ? 'Đã đánh dấu đã đọc.' : r.error.message); load('notifications'); }}/><form className="preference-row" onSubmit={async (e) => { e.preventDefault(); setBusy(true); const r = await api.updateNotificationPreferences({ in_app_enabled: preferences.in_app_enabled, email_enabled: preferences.email_enabled }); if (r.ok) { const saved = dataOf(r); setPreferences((current) => ({ ...current, ...saved })); notify('Đã lưu tùy chọn.'); } else notify(r.error?.message || 'Không thể lưu tùy chọn.'); setBusy(false); }}><strong>Tùy chọn thông báo</strong><label><input type="checkbox" checked={!!preferences.in_app_enabled} onChange={(e) => setPreferences((current) => ({ ...current, in_app_enabled: e.target.checked }))}/> Trong ứng dụng</label><label><input type="checkbox" checked={!!preferences.email_enabled} onChange={(e) => setPreferences((current) => ({ ...current, email_enabled: e.target.checked }))}/> Email</label><button className="button button-small" disabled={busy}>Lưu</button></form></>}
      {tab === 'reports' && <Rows rows={rows} empty="Bạn chưa gửi báo cáo nào." />}
      {nextCursor && <button className="button button-small load-more" disabled={busy} onClick={() => load(tab, nextCursor, true)}>Tải thêm</button>}
    </div>
  </section></div>;
}

function Rows({ rows, empty, onOpen, onRead, onRemove }) {
  if (!rows.length) return <p className="empty-state">{empty}</p>;
  return <div className="workspace-rows">{rows.map((row) => {
    const thread = row.thread || row;
    return <article key={row.id} className="workspace-row"><div><strong>{row.title || row.subject || row.message || row.reason || `#${row.id?.slice(0, 8)}`}</strong><p>{row.body || row.details || row.status || row.created_at || ''}</p></div>{onOpen && thread.id && <button className="button button-small" onClick={() => onOpen(thread)}>Mở bài</button>}{onRemove && row.id && <button className="button button-small" onClick={() => onRemove(row.id)}>Bỏ lưu</button>}{onRead && row.id && <button className="button button-small" onClick={() => onRead(row.id)}>Đã đọc</button>}</article>;
  })}</div>;
}

export function ReportDialog({ onClose, onSubmit, targetType, targetId }) {
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="composer-modal report-modal"><div className="composer-head"><div><div className="eyebrow muted-eyebrow">AN TOÀN CỘNG ĐỒNG</div><h2>Báo cáo nội dung</h2></div><button className="modal-close" onClick={onClose}><X size={19}/></button></div><form className="composer-form" onSubmit={(e) => { e.preventDefault(); const d = new FormData(e.currentTarget); onSubmit({ reason: d.get('reason'), details: d.get('details') }); }}><label>Đối tượng<select disabled value={targetType}><option value="thread">Bài viết</option><option value="comment">Bình luận</option><option value="account">Tài khoản</option></select></label><input type="hidden" name="target_id" value={targetId}/><label>Lý do<select name="reason"><option value="spam">Spam / quảng cáo</option><option value="abuse">Ngôn từ không phù hợp</option><option value="harassment">Quấy rối</option><option value="wrong_category">Sai danh mục</option><option value="misinformation">Thông tin sai lệch</option><option value="other">Khác</option></select></label><label>Chi tiết<textarea name="details" rows="4" maxLength="2000" placeholder="Mô tả vấn đề để moderator xem xét"/></label><button className="button button-primary">Gửi báo cáo</button></form></section></div>;
}
