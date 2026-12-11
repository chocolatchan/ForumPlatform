import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowLeft, ArrowUp, Bell, Bookmark, Check, ChevronDown, CircleHelp, Flame, Hash, LogOut, Menu, MessageCircle, Plus, Search, Send, Shield, Sparkles, ThumbsDown, ThumbsUp, UserRound, X } from 'lucide-react';
import { ApiClient } from './api.js';
import { MemberWorkspace, ReportDialog } from './member.jsx';
import { ControlPanel } from './control.jsx';
import './styles.css';

const api = new ApiClient('/api/v1');
const unwrap = (value) => value?.items || value?.data?.items || (Array.isArray(value) ? value : []);
const payload = (result) => result?.data?.data ?? result?.data;
const avatarColor = (name = '') => ['#e5a057', '#9b8de0', '#56a69a', '#dc7894'][name.charCodeAt(0) % 4];
const shortDate = (value) => value ? new Intl.DateTimeFormat('vi-VN', { dateStyle: 'medium' }).format(new Date(value)) : 'mới đây';

function App() {
  const [user, setUser] = useState(null);
  const [categories, setCategories] = useState([]);
  const [threads, setThreads] = useState([]);
  const [authors, setAuthors] = useState({});
  const authorsRef = useRef({});
  const loadAuthors = useCallback(async (items) => {
    const missing = [...new Set(items.map((item) => item.author_id).filter((id) => id && !authorsRef.current[id]))];
    if (!missing.length) return;
    missing.forEach((id) => { authorsRef.current[id] = null; });
    const profiles = await Promise.all(missing.map(async (id) => {
      const response = await api.getUserProfile(id);
      return response.ok ? [id, payload(response)] : [id, null];
    }));
    const resolved = Object.fromEntries(profiles.filter(([, profile]) => profile));
    Object.assign(authorsRef.current, resolved);
    setAuthors((current) => ({ ...current, ...resolved }));
  }, []);
  const [activeCategory, setActiveCategory] = useState('');
  const [route, setRoute] = useState(window.location.pathname);
  const [selectedThread, setSelectedThread] = useState(null);
  const [comments, setComments] = useState([]);
  const [commentsCursor, setCommentsCursor] = useState(null);
  const [query, setQuery] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [authMode, setAuthMode] = useState('closed');
  const [showComposer, setShowComposer] = useState(false);
  const [showWorkspace, setShowWorkspace] = useState(false);
  const [workspaceTab, setWorkspaceTab] = useState('profile');
  const [reportTarget, setReportTarget] = useState(null);
  const [recoveryToken, setRecoveryToken] = useState('');
  const [showControl, setShowControl] = useState(false);
  const [suggestions, setSuggestions] = useState([]);
  const [nextCursor, setNextCursor] = useState(null);
  const [searchMode, setSearchMode] = useState(false);
  const [searchTag, setSearchTag] = useState(null);
  const [publicProfile, setPublicProfile] = useState(null);
  const [mobileNav, setMobileNav] = useState(false);
  const [pendingVotes, setPendingVotes] = useState(() => new Set());
  const voteLocks = useRef(new Set());

  const refreshFeed = useCallback(async () => {
    const [cats, list] = await Promise.all([api.getCategories(), api.getThreads(20, null, activeCategory || null)]);
    if (cats.ok) setCategories(unwrap(cats.data));
    if (list.ok) {
      const items = unwrap(list.data);
      const votes = items.length ? await api.getVoteStates(items.map((item) => item.id)) : null;
      const voteById = new Map(votes?.ok ? unwrap(votes.data).map((item) => [item.target_id, item]) : []);
      setThreads(items.map((item) => ({ ...item, score: voteById.get(item.id)?.score ?? 0, my_vote: voteById.get(item.id)?.my_vote ?? null })));
      setNextCursor(list.data?.next_cursor || null);
      await loadAuthors(items);
    }
  }, [activeCategory, loadAuthors]);


  const openComposer = async () => {
    const result = await api.getCategories();
    if (result.ok) setCategories(unwrap(result.data));
    else flash(result.error?.message || 'Không tải được danh sách danh mục.');
    setShowComposer(true);
  };

  const restoreSession = useCallback(async () => {
    await api.refreshAccessToken();
    const session = await api.getSession();
    if (session.ok) setUser(payload(session)?.user || null);
  }, []);

  useEffect(() => { refreshFeed(); restoreSession(); }, [refreshFeed, restoreSession]);
  useEffect(() => {
    if (query.trim().length < 2 || /^(#|tag:)/i.test(query.trim())) { setSuggestions([]); return; }
    const timer = setTimeout(async () => { const r = await api.getSearchSuggestions(query.trim()); if (r.ok) setSuggestions(payload(r)?.suggestions || []); }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  useEffect(() => {
    const timer = window.setInterval(async () => {
      const result = await api.getCategories();
      if (result.ok) setCategories(unwrap(result.data));
    }, 15000);
    return () => window.clearInterval(timer);
  }, []);
  // The current API has no websocket/SSE subscription. Poll the active feed and
  // open thread so actions from another browser window appear without a reload.
  useEffect(() => {
    const timer = window.setInterval(async () => {
      const threadMatch = route.match(/^\/threads\/([^/]+)$/);
      if (threadMatch) {
      const [thread, replies] = await Promise.all([
          api.getThread(threadMatch[1]),
          api.getComments(threadMatch[1]),
        ]);
        const replyItems = replies.ok ? unwrap(replies.data) : [];
        const voteStates = await api.getVoteStates([threadMatch[1]], replyItems.map((item) => item.id));
        const voteById = new Map(voteStates?.ok
          ? unwrap(voteStates.data).map((item) => [item.target_id, item])
          : []);
        if (thread.ok) {
          const fresh = payload(thread);
          loadAuthors([fresh]);
          const voteState = voteById.get(fresh.id);
          setSelectedThread((old) => old?.id === fresh.id
            ? { ...fresh, score: voteState ? voteState.score : old.score, my_vote: voteState ? voteState.my_vote : old.my_vote }
            : { ...fresh, score: voteState?.score, my_vote: voteState?.my_vote });
        }
        if (replies.ok) {
          setComments((current) => {
            const oldComments = new Map(current.map((item) => [item.id, item]));
            return replyItems.map((item) => {
              const voteState = voteById.get(item.id);
              const old = oldComments.get(item.id);
              return {
                ...item,
                score: voteState ? voteState.score : old?.score,
                my_vote: voteState ? voteState.my_vote : old?.my_vote,
              };
            });
          });
        }
        return;
      }

      const response = searchMode
        ? await api.searchThreads(searchTag ? null : query, activeCategory || null, searchTag)
        : await api.getThreads(20, null, activeCategory || null);
      if (!response.ok) return;
      const incoming = unwrap(response.data).map((item) => {
        const normalized = searchMode ? { ...item, id: item.thread_id, body: item.snippet } : item;
        return normalized;
      });
      const voteStates = incoming.length
        ? await api.getVoteStates(incoming.map((item) => item.id))
        : null;
      const voteById = new Map(voteStates?.ok
        ? unwrap(voteStates.data).map((item) => [item.target_id, item])
        : []);
      setThreads((current) => {
        const oldThreads = new Map(current.map((item) => [item.id, item]));
        return incoming.map((item) => {
          const old = oldThreads.get(item.id);
          const voteState = voteById.get(item.id);
          return {
            ...item,
            score: voteState ? voteState.score : old?.score,
            my_vote: voteState ? voteState.my_vote : old?.my_vote,
          };
        });
      });
      loadAuthors(incoming);
      setNextCursor(response.data?.next_cursor || null);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeCategory, query, route, searchMode, searchTag, loadAuthors]);
  useEffect(() => {
    const onPop = () => setRoute(window.location.pathname);
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  useEffect(() => {
    const match = route.match(/^\/threads\/([^/]+)$/);
    if (!match) { setSelectedThread(null); return; }
    let mounted = true;
    (async () => {
      const [thread, replies] = await Promise.all([api.getThread(match[1]), api.getComments(match[1])]);
      if (!mounted) return;
      const replyItems = replies.ok ? unwrap(replies.data) : [];
      const votes = await api.getVoteStates([match[1]], replyItems.map((item) => item.id));
      if (!mounted) return;
      const voteById = new Map(votes.ok ? unwrap(votes.data).map((item) => [item.target_id, item]) : []);
      if (thread.ok) {
        const item = payload(thread);
        const vote = voteById.get(item.id);
        setSelectedThread({ ...item, score: vote?.score ?? 0, my_vote: vote?.my_vote ?? null });
        loadAuthors([item]);
      } else { setNotice(thread.error?.message || 'Không tải được bài viết.'); navigate('/'); }
      if (replies.ok) {
        setComments(replyItems.map((item) => ({ ...item, score: voteById.get(item.id)?.score ?? 0, my_vote: voteById.get(item.id)?.my_vote ?? null })));
        setCommentsCursor(replies.data?.next_cursor || null);
      }
      api.recordThreadView(match[1]);
    })();
    return () => { mounted = false; };
  }, [route, loadAuthors]);

  const navigate = (path) => { window.history.pushState({}, '', path); setRoute(path); window.scrollTo(0, 0); setMobileNav(false); };
  const returnToFeed = () => {
    setSelectedThread(null);
    setComments([]);
    setCommentsCursor(null);
    navigate('/');
    refreshFeed();
  };
  const flash = (message) => { setNotice(message); window.setTimeout(() => setNotice(''), 4500); };
  const signOut = async () => { await api.logout(); api.clearAccessToken(); setUser(null); flash('Bạn đã đăng xuất.'); };
  const submitAuth = async (event) => {
    event.preventDefault(); setBusy(true);
    const data = new FormData(event.currentTarget);
    let result;
    if (authMode === 'register') {
      result = await api.register(data.get('username'), data.get('email'), data.get('password'));
      if (result.ok) { setAuthMode('verify'); flash('Nếu thông tin hợp lệ, mã xác minh đã được gửi đến email.'); }
    } else if (authMode === 'verify') {
      result = await api.verifyOtp(data.get('email'), data.get('otp'));
      if (result.ok) { setAuthMode('login'); flash('Tài khoản đã được xác minh. Hãy đăng nhập.'); }
    } else if (authMode === 'recovery') {
      result = await api.requestRecovery(data.get('email'));
      if (result.ok) { setAuthMode('recovery-verify'); flash('Nếu tài khoản tồn tại, mã khôi phục đã được gửi.'); }
    } else if (authMode === 'recovery-verify') {
      result = await api.verifyRecovery(data.get('email'), data.get('otp'));
      if (result.ok) { setRecoveryToken(payload(result)?.reset_token || ''); setAuthMode('recovery-reset'); }
    } else if (authMode === 'recovery-reset') {
      result = await api.resetPassword(recoveryToken, data.get('new_password'));
      if (result.ok) { setAuthMode('login'); flash('Mật khẩu đã được đặt lại.'); }
    } else {
      result = await api.login(data.get('login'), data.get('password'));
      if (result.ok) { const response = payload(result); setUser(response?.user || null); setAuthMode('closed'); navigate('/'); }
    }
    if (result && !result.ok) flash(result.error?.message || 'Có lỗi xảy ra. Vui lòng thử lại.');
    setBusy(false);
  };
  const vote = async (thread, value) => {
    if (!user) return flash('Đăng nhập để bình chọn.');
    const key = `thread:${thread.id}`;
    if (voteLocks.current.has(key)) return;
    voteLocks.current.add(key);
    setPendingVotes((current) => new Set(current).add(key));
    try {
      const result = await api.voteThread(thread.id, value);
      if (!result.ok) {
        flash(`${result.error?.message || 'Không thể ghi nhận bình chọn.'}${result.error?.requestId ? ` (request ${result.error.requestId})` : ''}`);
        return;
      }
      const confirmed = await api.getThreadVote(thread.id);
      const state = confirmed.ok ? payload(confirmed) : payload(result);
      if (confirmed.ok && state.my_vote !== payload(result)?.my_vote) {
        flash('Vote đã được nhận nhưng không xuất hiện khi đọc lại trạng thái. Hãy gửi log Gateway/Interaction Service.');
      }
      setThreads((current) => current.map((item) => item.id === thread.id
        ? { ...item, score: state.score, my_vote: state.my_vote }
        : item));
      setSelectedThread((current) => current?.id === thread.id
        ? { ...current, score: state.score, my_vote: state.my_vote }
        : current);
    } finally {
      voteLocks.current.delete(key);
      setPendingVotes((current) => { const next = new Set(current); next.delete(key); return next; });
    }
  };
  const voteComment = async (commentId, value) => {
    if (!user) return flash('Đăng nhập để bình chọn.');
    const key = `comment:${commentId}`;
    if (voteLocks.current.has(key)) return;
    voteLocks.current.add(key);
    setPendingVotes((current) => new Set(current).add(key));
    try {
      const result = await api.voteComment(commentId, value);
      if (!result.ok) {
        flash(`${result.error?.message || 'Không thể ghi nhận bình chọn.'}${result.error?.requestId ? ` (request ${result.error.requestId})` : ''}`);
        return;
      }
      const confirmed = await api.getCommentVote(commentId);
      const state = confirmed.ok ? payload(confirmed) : payload(result);
      if (confirmed.ok && state.my_vote !== payload(result)?.my_vote) {
        flash('Vote bình luận đã được nhận nhưng không xuất hiện khi đọc lại trạng thái. Hãy gửi log Gateway/Interaction Service.');
      }
      setComments((current) => current.map((item) => item.id === commentId
        ? { ...item, score: state.score, my_vote: state.my_vote }
        : item));
    } finally {
      voteLocks.current.delete(key);
      setPendingVotes((current) => { const next = new Set(current); next.delete(key); return next; });
    }
  };
  const openThread = (thread) => navigate(`/threads/${thread.id}`);
  const searchSubmit = async (event) => {
    event.preventDefault();
    const term = query.trim();
    if (!term) { setSearchMode(false); setSearchTag(null); return refreshFeed(); }
    const tag = term.match(/^(?:#|tag:)([\p{L}\p{N}_-]{1,40})$/u)?.[1] || null;
    const result = await api.searchThreads(tag ? null : term, activeCategory || null, tag);
    if (result.ok) { setSearchMode(true); setSearchTag(tag); setThreads(unwrap(result.data).map((item) => ({ ...item, id: item.thread_id, body: item.snippet }))); setNextCursor(result.data?.next_cursor || null); setSuggestions([]); }
    else flash(result.error?.message || 'Tìm kiếm thất bại.');
  };
  const loadMore = async () => {
    if (!nextCursor) return;
    const r = searchMode ? await api.searchThreads(searchTag ? null : query, activeCategory || null, searchTag, 20, nextCursor) : await api.getThreads(20, nextCursor, activeCategory || null);
    if (r.ok) { const next = unwrap(r.data); setThreads((old) => [...old, ...(searchMode ? next.map((item) => ({ ...item, id: item.thread_id, body: item.snippet })) : next)]); setNextCursor(r.data?.next_cursor || null); }
    else flash(r.error.message);
  };
  const showPublicProfile = async (id) => { const [p, rep] = await Promise.all([api.getUserProfile(id), api.getUserReputation(id)]); if (!p.ok) return flash(p.error.message); const profile = payload(p); authorsRef.current[id] = profile; setAuthors((current) => ({ ...current, [id]: profile })); setPublicProfile({ ...profile, reputation: payload(rep)?.reputation_score ?? 0 }); };
  const categoryName = (id) => categories.find((item) => item.id === id)?.name || 'Thảo luận chung';
  const filteredThreads = useMemo(() => threads, [threads]);
  const toggleBookmark = async (threadId) => {
    if (!user) return setAuthMode('login');
    const result = await api.bookmarkThread(threadId);
    flash(result.ok ? 'Đã lưu bài viết.' : result.error?.message || 'Không thể lưu bài viết.');
  };
  const sendReport = async ({ reason, details }) => {
    if (!user) { setReportTarget(null); return setAuthMode('login'); }
    const result = await api.createReport(reportTarget.targetType, reportTarget.targetId, reason, details);
    if (result.ok) { setReportTarget(null); flash('Đã gửi báo cáo cho moderator.'); }
    else flash(result.error?.message || 'Không thể gửi báo cáo.');
  };

  return <div className="app-shell">
    <header className="topbar">
      <button className="brand" onClick={() => navigate('/')} aria-label="Về trang chủ"><span className="brand-mark"><Sparkles size={19} /></span><span>forum<span className="brand-dot">.</span></span></button>
      <form className="search-box search-wrap" onSubmit={searchSubmit}><Search size={17} /><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Tìm bài viết hoặc #tag..." aria-label="Tìm kiếm" /><kbd>↵</kbd>{suggestions.length > 0 && <div className="suggestion-menu">{suggestions.map((item) => <button type="button" key={item} onClick={() => { setQuery(item); setTimeout(() => document.querySelector('.search-box')?.requestSubmit(), 0); }}>{item}</button>)}</div>}</form>
      <div className="top-actions">
        {user ? <><button className="top-link" onClick={() => { setWorkspaceTab('notifications'); setShowWorkspace(true); }}><Bell size={17}/> <span>Thông báo</span></button>{['moderator', 'admin'].includes(user.role) && <button className="top-link" onClick={() => setShowControl(true)}><Shield size={17}/> <span>{user.role === 'admin' ? 'Quản trị' : 'Kiểm duyệt'}</span></button>}<button className="profile-button" onClick={() => { setWorkspaceTab('profile'); setShowWorkspace(true); }}><span className="avatar mini" style={{ background: avatarColor(user.username) }}>{user.username?.[0]?.toUpperCase()}</span><span className="profile-name">{user.display_name || user.username}</span><ChevronDown size={15} /></button><button className="icon-button" title="Đăng xuất" onClick={signOut}><LogOut size={18} /></button></> : <><button className="text-button" onClick={() => setAuthMode('login')}>Đăng nhập</button><button className="button button-primary button-small" onClick={() => setAuthMode('register')}>Tham gia miễn phí</button></>}
        <button className="mobile-menu icon-button" onClick={() => setMobileNav(!mobileNav)}><Menu size={20} /></button>
      </div>
    </header>

    {notice && <div className="toast" role="status"><Check size={17} />{notice}<button onClick={() => setNotice('')}><X size={15} /></button></div>}
    <div className={`layout ${mobileNav ? 'nav-open' : ''}`}>
      <aside className="sidebar">
        <div className="side-label">KHÔNG GIAN CỦA BẠN</div>
        <button className={`side-link ${!activeCategory ? 'selected' : ''}`} onClick={() => { setActiveCategory(''); navigate('/'); }}><Flame size={18} />Bảng tin<span className="side-count">{threads.length}</span></button>
        <button className="side-link" onClick={() => user ? openComposer() : setAuthMode('login')}><Plus size={18} />Tạo bài viết</button>
        {user && <button className="side-link" onClick={() => { setWorkspaceTab('profile'); setShowWorkspace(true); }}><UserRound size={17}/>Hồ sơ & bảo mật</button>}
        {user && <button className="side-link" onClick={() => { setWorkspaceTab('notifications'); setShowWorkspace(true); }}><Bell size={17}/>Thông báo</button>}
        {['moderator', 'admin'].includes(user?.role) && <button className="side-link" onClick={() => setShowControl(true)}><Shield size={17}/>{user.role === 'admin' ? 'Quản trị danh mục & user' : 'Hàng đợi kiểm duyệt'}</button>}
        <div className="side-label category-label">DANH MỤC <button title="Tất cả danh mục" onClick={() => setActiveCategory('')}><ArrowUp size={14} /></button></div>
        {categories.map((category) => <button key={category.id} className={`side-link category-link ${activeCategory === category.id ? 'selected' : ''}`} onClick={() => { setActiveCategory(category.id); setSearchMode(false); setSearchTag(null); navigate('/'); }}><span className="category-hash"><Hash size={15} /></span>{category.name}</button>)}
        {!categories.length && <div className="side-empty">Danh mục sẽ hiện tại đây.</div>}
        <div className="sidebar-card"><div className="sidebar-card-icon"><CircleHelp size={18} /></div><strong>Cùng nhau xây dựng</strong><p>Một cộng đồng cởi mở để học hỏi và chia sẻ điều bạn biết.</p><button onClick={() => setAuthMode('register')}>Tìm hiểu thêm <ArrowUp size={14} /></button></div>
        <div className="side-footer">Điều khoản · Quyền riêng tư<br/>© 2026 Forum Platform</div>
      </aside>

      <main className="main-content">
        {selectedThread ? <ThreadDetail thread={{ ...selectedThread, author: authors[selectedThread.author_id] || selectedThread.author }} comments={comments} user={user} pendingVotes={pendingVotes} commentsCursor={commentsCursor} onLoadComments={async () => { const c = await api.getComments(selectedThread.id, 50, commentsCursor); if (c.ok) { setComments((old) => [...old, ...unwrap(c.data)]); setCommentsCursor(c.data?.next_cursor || null); } }} onProfile={showPublicProfile} onBack={returnToFeed} onComment={async (body, parentId) => { const r = await api.createComment(selectedThread.id, body, parentId); if (r.ok) { const c = await api.getComments(selectedThread.id); setComments(unwrap(c.data)); setCommentsCursor(c.data?.next_cursor || null); } else flash(r.error?.message || 'Không thể gửi bình luận.'); }} onVote={vote} onVoteComment={voteComment} onBookmark={toggleBookmark} onReport={(type, id) => setReportTarget({ targetType: type, targetId: id })} onRequireAuth={() => setAuthMode('login')} onRefresh={async () => { const [t, c] = await Promise.all([api.getThread(selectedThread.id), api.getComments(selectedThread.id)]); const replyItems = c.ok ? unwrap(c.data) : []; const votes = await api.getVoteStates([selectedThread.id], replyItems.map((item) => item.id)); const voteById = new Map(votes.ok ? unwrap(votes.data).map((item) => [item.target_id, item]) : []); if (t.ok) { const item = payload(t); const vote = voteById.get(item.id); setSelectedThread({ ...item, score: vote?.score ?? 0, my_vote: vote?.my_vote ?? null }); } if (c.ok) { setComments(replyItems.map((item) => ({ ...item, score: voteById.get(item.id)?.score ?? 0, my_vote: voteById.get(item.id)?.my_vote ?? null }))); setCommentsCursor(c.data?.next_cursor || null); } }} /> : <>
<section className="feed-section">
            <div className="feed-heading"><div><div className="eyebrow muted-eyebrow">{searchMode ? 'KẾT QUẢ TÌM KIẾM' : 'KHÁM PHÁ CỘNG ĐỒNG'}</div><h2>{searchMode ? (searchTag ? `Bài viết có tag “${searchTag}”` : `Kết quả cho “${query}”`) : activeCategory ? categoryName(activeCategory) : 'Bài viết mới nhất'}</h2></div><div className="feed-controls"><button className="sort-button" onClick={() => { setSearchMode(false); setSearchTag(null); setActiveCategory(''); refreshFeed(); }}><Flame size={16}/> Mới nhất <ChevronDown size={14}/></button><button className="button button-primary" onClick={() => user ? openComposer() : setAuthMode('login')}><Plus size={17}/> Tạo bài viết</button></div></div>
            <div className="thread-list">{filteredThreads.map((thread) => <ThreadCard key={thread.id} thread={{ ...thread, author: authors[thread.author_id] || thread.author }} category={categoryName(thread.category_id)} onOpen={() => openThread(thread)} onBookmark={() => toggleBookmark(thread.id)} onReport={() => setReportTarget({ targetType: 'thread', targetId: thread.id })} />)}
              {!filteredThreads.length && <div className="empty-panel"><div className="empty-icon"><MessageCircle size={23}/></div><h3>Chưa có cuộc trò chuyện nào</h3><p>Hãy là người đầu tiên chia sẻ một ý tưởng với cộng đồng.</p><button className="button button-primary" onClick={() => user ? openComposer() : setAuthMode('register')}><Plus size={16}/> Tạo bài viết đầu tiên</button></div>}
              {nextCursor && <button className="button button-small load-more" onClick={loadMore}>Tải thêm bài viết</button>}
            </div>
          </section>
        </>}
      </main>
      <aside className="right-rail"><div className="rail-card trend-card"><div className="rail-heading"><span><Flame size={17}/> Đang được quan tâm</span><button aria-label="Xem thêm"><ArrowUp size={15}/></button></div>{filteredThreads.slice(0, 4).map((thread, i) => <button className="trend-item" key={thread.id} onClick={() => openThread(thread)}><span className="trend-number">0{i + 1}</span><span><strong>{thread.title}</strong><small>{thread.comment_count || 0} bình luận · {categoryName(thread.category_id)}</small></span></button>)}{!filteredThreads.length && <p className="rail-empty">Chủ đề nổi bật sẽ xuất hiện tại đây.</p>}</div>
        <div className="rail-card community-card"><div className="community-mark"><Sparkles size={18}/></div><div><strong>Góc cộng đồng</strong><p>Chia sẻ tử tế. Hỏi điều bạn chưa biết. Giúp nhau cùng tiến bộ.</p></div></div>
      </aside>
    </div>
    {authMode !== 'closed' && <AuthDialog mode={authMode} busy={busy} onMode={setAuthMode} onSubmit={submitAuth} onClose={() => setAuthMode('closed')} />}
    {showWorkspace && <MemberWorkspace key={workspaceTab} initialTab={workspaceTab} api={api} onClose={() => setShowWorkspace(false)} notify={flash} openThread={(t) => { setShowWorkspace(false); openThread(t); }} />}
    {showControl && <ControlPanel api={api} role={user?.role} notify={flash} onCategoriesChange={refreshFeed} onClose={() => setShowControl(false)} />}
    {publicProfile && <PublicProfileDialog profile={publicProfile} onClose={() => setPublicProfile(null)} />}
    {reportTarget && <ReportDialog targetType={reportTarget.targetType} targetId={reportTarget.targetId} onClose={() => setReportTarget(null)} onSubmit={sendReport} />}
    {showComposer && <Composer categories={categories} busy={busy} onClose={() => setShowComposer(false)} onSubmit={async (values) => { setBusy(true); let imageIds = []; if (values.file) { const upload = await api.uploadImage(values.file); if (!upload.ok) { setBusy(false); return flash(upload.error?.message || 'Tải ảnh thất bại.'); } imageIds = [payload(upload)?.id].filter(Boolean); } const created = await api.createThread(values.title, values.body, values.category, imageIds, values.tags); setBusy(false); if (created.ok) { setShowComposer(false); await refreshFeed(); const thread = payload(created); if (thread?.id) openThread(thread); else flash('Đã đăng bài viết.'); } else flash(created.error?.message || 'Không thể đăng bài viết.'); }} />}
  </div>;
}

function ThreadCard({ thread, category, onOpen, onBookmark, onReport }) {
  const name = thread.author?.display_name || thread.author_username || thread.author?.username || (thread.author_id ? `Thành viên ${thread.author_id.slice(0, 8)}` : 'thành viên');
  const avatar = thread.author?.avatar_url;
  return <article className="thread-card"><div className="thread-main"><div className="thread-meta"><span className="category-pill"><span/> {category}</span><span className="meta-dot">·</span><span>{shortDate(thread.created_at)}</span>{thread.is_pinned && <span className="pinned-tag">ĐÃ GHIM</span>}</div><button className="thread-title" onClick={onOpen}>{thread.title}</button><p className="thread-excerpt">{thread.body || thread.content}</p>{thread.tags?.length > 0 && <div className="thread-tags">{thread.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>}{thread.image_ids?.map((imageId) => <img key={imageId} className="thread-image" src={`/api/v1/uploads/images/${imageId}`} alt={`Ảnh đính kèm trong ${thread.title}`} loading="lazy"/>)}<div className="thread-bottom"><div className="author"><span className="avatar" style={{ background: avatarColor(name) }}>{avatar ? <img src={avatar} alt=""/> : name[0]?.toUpperCase()}</span><span>{name}</span></div><div className="thread-stats"><span><ThumbsUp size={15}/>{thread.view_count ?? 0}</span><button title="Lưu bài viết" onClick={onBookmark}><Bookmark size={16}/></button><button title="Báo cáo" onClick={onReport}>⚑</button></div></div></div></article>;
}

function ThreadDetail({ thread, comments, user, pendingVotes, onBack, onComment, onVote, onVoteComment, onBookmark, onReport, onRequireAuth, onRefresh, onProfile, commentsCursor, onLoadComments }) {
  const [reply, setReply] = useState(''); const [parentId, setParentId] = useState(null); const [sending, setSending] = useState(false);
  const name = thread.author?.display_name || thread.author_username || thread.author?.username || 'thành viên';
  const avatar = thread.author?.avatar_url;
  const canEdit = user && (user.id === thread.author_id || ['moderator', 'admin'].includes(user.role));
  const action = async (result) => { if (result.ok) await onRefresh(); else alert(result.error?.message || 'Thao tác thất bại.'); };
  const submit = async (event) => { event.preventDefault(); if (!user) return onRequireAuth(); if (!reply.trim()) return; setSending(true); await onComment(reply, parentId); setReply(''); setParentId(null); setSending(false); };
  return <div className="detail-page"><button className="back-link" onClick={onBack}><ArrowLeft size={17}/> Quay lại bảng tin</button><article className="detail-article"><div className="thread-meta"><span className="category-pill"><span/>{thread.category?.name || 'Thảo luận chung'}</span><span className="meta-dot">·</span>{shortDate(thread.created_at)}{thread.is_locked && <span className="pinned-tag">ĐÃ KHÓA</span>}</div><h1>{thread.title}</h1><div className="detail-author"><span className="avatar large" style={{ background: avatarColor(name) }}>{avatar ? <img src={avatar} alt=""/> : name[0]?.toUpperCase()}</span><button className="author-link" onClick={() => onProfile(thread.author_id)}><strong>{name}</strong><small>Xem hồ sơ</small></button></div><div className="detail-body">{(thread.body || thread.content || '').split('\n').map((line, i) => <p key={i}>{line}</p>)}</div>{thread.image_ids?.map((imageId) => <img key={imageId} className="detail-image" src={`/api/v1/uploads/images/${imageId}`} alt={`Ảnh đính kèm trong ${thread.title}`}/>)}<div className="detail-actions"><button className={thread.my_vote === 1 ? 'vote-active' : ''} disabled={pendingVotes.has(`thread:${thread.id}`)} aria-busy={pendingVotes.has(`thread:${thread.id}`)} aria-pressed={thread.my_vote === 1} onClick={() => onVote(thread, 1)}><ThumbsUp size={16}/> Thích</button><span className="detail-vote-score">{thread.score ?? 0}</span><button className={thread.my_vote === -1 ? 'vote-active' : ''} disabled={pendingVotes.has(`thread:${thread.id}`)} aria-busy={pendingVotes.has(`thread:${thread.id}`)} aria-pressed={thread.my_vote === -1} onClick={() => onVote(thread, -1)}><ThumbsDown size={16}/> Downvote</button><button onClick={() => onBookmark(thread.id)}><Bookmark size={17}/> Lưu bài</button><button onClick={() => onReport('thread', thread.id)}>Báo cáo bài</button><button onClick={() => onReport('account', thread.author_id)}>Báo cáo tác giả</button>{canEdit && <><button onClick={async () => { const title = prompt('Tiêu đề mới', thread.title); if (title === null) return; const body = prompt('Nội dung mới', thread.body); if (body !== null) action(await api.editThread(thread.id, title, body, thread.tags || [])); }}>Sửa</button><button onClick={async () => { if (confirm('Xóa bài viết này?')) { const r = await api.deleteThread(thread.id); if (r.ok) onBack(); else alert(r.error?.message); } }}>Xóa</button></>}{['moderator', 'admin'].includes(user?.role) && <><button onClick={() => { const reason = prompt('Lý do ghim bài viết', 'Thông báo của cộng đồng'); if (reason !== null) action(api.applyProactiveModerationAction({ action: 'pin', target_type: 'thread', target_id: thread.id, reason, metadata: { is_pinned: !thread.is_pinned } })); }}>{thread.is_pinned ? 'Bỏ ghim' : 'Ghim'}</button><button onClick={() => { const reason = prompt('Lý do khóa bài viết', 'Cần moderator xem xét'); if (reason !== null) action(api.applyProactiveModerationAction({ action: 'lock', target_type: 'thread', target_id: thread.id, reason, metadata: { is_locked: !thread.is_locked } })); }}>{thread.is_locked ? 'Mở khóa' : 'Khóa'}</button></>}</div></article><section className="comments-section"><div className="comments-heading"><h2>Bình luận <span>{comments.length}</span></h2></div><form className="comment-form" onSubmit={submit}><span className="avatar" style={{ background: avatarColor(user?.username || 'g') }}>{user?.username?.[0]?.toUpperCase() || 'G'}</span><div className="comment-input-wrap">{parentId && <button type="button" className="text-button" onClick={() => setParentId(null)}>Đang trả lời · hủy</button>}<textarea value={reply} onChange={(e) => setReply(e.target.value)} placeholder={user ? 'Chia sẻ suy nghĩ của bạn...' : 'Đăng nhập để tham gia cuộc trò chuyện'} rows="3"/><div className="comment-form-foot"><span>Hãy giữ cuộc trò chuyện tôn trọng và hữu ích.</span><button className="button button-primary button-small" disabled={sending || !reply.trim()}><Send size={15}/> Gửi bình luận</button></div></div></form><div className="comment-list">{comments.map((comment) => { const author = comment.author_username || comment.author_id?.slice(0, 8) || 'thành viên'; const owns = user && user.id === comment.author_id; return <article className="comment-item" key={comment.id}><span className="avatar" style={{ background: avatarColor(author) }}>{author[0]?.toUpperCase()}</span><div className="comment-content"><div className="comment-meta"><strong>{author}</strong><span>·</span><span>{shortDate(comment.created_at)}</span></div><p>{comment.body || comment.content}</p><div className="comment-tools">{owns && <button onClick={async () => { const v = prompt('Nội dung bình luận mới', comment.body); if (v) action(await api.editComment(comment.id, v)); }}>Sửa</button>}{owns && <button onClick={() => { if (confirm('Xóa bình luận?')) action(api.deleteComment(comment.id)); }}>Xóa</button>}<button onClick={() => setParentId(comment.id)}>Trả lời</button><button onClick={() => onReport('comment', comment.id)}>Báo cáo</button><button className={comment.my_vote === 1 ? 'vote-active' : ''} disabled={pendingVotes.has(`comment:${comment.id}`)} aria-busy={pendingVotes.has(`comment:${comment.id}`)} aria-pressed={comment.my_vote === 1} title="Upvote" onClick={() => onVoteComment(comment.id, 1)}><ThumbsUp size={14}/></button><span className="comment-vote-score">{comment.score ?? 0}</span><button className={comment.my_vote === -1 ? 'vote-active' : ''} disabled={pendingVotes.has(`comment:${comment.id}`)} aria-busy={pendingVotes.has(`comment:${comment.id}`)} aria-pressed={comment.my_vote === -1} title="Downvote" onClick={() => onVoteComment(comment.id, -1)}><ThumbsDown size={14}/></button>{user?.id === thread.author_id && <button onClick={() => action(api.setBestAnswer(thread.id, comment.id))}>Chọn câu trả lời hay nhất</button>}</div></div></article>; })}{!comments.length && <div className="comment-empty">Chưa có bình luận. Hãy mở đầu cuộc trò chuyện.</div>}</div>{commentsCursor && <button className="button button-small load-more" onClick={onLoadComments}>Tải thêm bình luận</button>}</section></div>;
}

function AuthDialog({ mode, busy, onMode, onSubmit, onClose }) {
  if (mode === 'closed') return null;
  const register = mode === 'register'; const verify = mode === 'verify';
  const recovery = mode === 'recovery'; const recoveryVerify = mode === 'recovery-verify'; const recoveryReset = mode === 'recovery-reset';
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="auth-modal" aria-labelledby="auth-title"><button className="modal-close" onClick={onClose} aria-label="Đóng"><X size={19}/></button><div className="modal-brand"><span className="brand-mark"><Sparkles size={19}/></span></div><div className="eyebrow muted-eyebrow">{verify ? 'XÁC MINH TÀI KHOẢN' : recovery || recoveryVerify || recoveryReset ? 'KHÔI PHỤC TÀI KHOẢN' : 'CHÀO MỪNG'}</div><h2 id="auth-title">{verify ? 'Kiểm tra email' : recovery ? 'Quên mật khẩu?' : recoveryVerify ? 'Nhập mã khôi phục' : recoveryReset ? 'Đặt mật khẩu mới' : register ? 'Tạo tài khoản' : 'Đăng nhập'}</h2><p className="modal-description">{recovery || recoveryVerify ? 'Nếu thông tin hợp lệ, mã xác minh sẽ được gửi đến email.' : recoveryReset ? 'Chọn mật khẩu mới cho tài khoản.' : verify ? 'Nhập email và mã OTP 6 chữ số chúng tôi đã gửi.' : 'Tham gia cộng đồng để chia sẻ và học hỏi mỗi ngày.'}</p><form onSubmit={onSubmit} className="auth-form">{register && <label>Tên đăng nhập<input name="username" placeholder="nguyen_van_a" minLength="3" maxLength="32" pattern="[A-Za-z0-9_]{3,32}" title="Dùng 3–32 ký tự: chữ không dấu, số hoặc dấu gạch dưới (_). Ví dụ: nguyen_van_a" required/><small className="field-hint">Chỉ dùng chữ không dấu, số và dấu _. Ví dụ: nguyen_van_a</small></label>}{(register || verify || recovery || recoveryVerify) && <label>Email<input name="email" type="email" placeholder="ban@email.com" required autoComplete="email"/></label>}{(verify || recoveryVerify) && <label>Mã OTP<input name="otp" inputMode="numeric" pattern="[0-9]{6}" placeholder="000000" required/></label>}{recoveryReset && <label>Mật khẩu mới<input name="new_password" type="password" minLength="8" required autoComplete="new-password"/></label>}{!verify && !recovery && !recoveryVerify && !recoveryReset && <>{!register && <label>Email hoặc tên người dùng<input name="login" placeholder="email hoặc username" required autoComplete="username"/></label>}<label>Mật khẩu<input name="password" type="password" placeholder="Ít nhất 8 ký tự" minLength="8" required autoComplete={register ? 'new-password' : 'current-password'}/></label></>}<button className="button button-primary auth-submit" disabled={busy}>{busy ? 'ĐANG XỬ LÝ...' : recovery ? 'Gửi mã khôi phục' : recoveryVerify ? 'Xác minh mã' : recoveryReset ? 'Lưu mật khẩu mới' : verify ? 'Xác minh tài khoản' : register ? 'Tạo tài khoản miễn phí' : 'Đăng nhập'}</button></form>{verify && <div className="auth-switch"><button onClick={async () => { const email = document.querySelector('input[name=email]')?.value; const r = await api.resendOtp(email); alert(r.ok ? 'Đã gửi lại mã.' : r.error?.message); }}>Gửi lại OTP</button></div>}{!verify && !recoveryVerify && !recoveryReset && <div className="auth-switch">{recovery ? 'Nhớ ra mật khẩu?' : register ? 'Đã có tài khoản?' : 'Chưa có tài khoản?'} <button onClick={() => onMode(recovery ? 'login' : register ? 'login' : 'register')}>{recovery ? 'Đăng nhập' : register ? 'Đăng nhập' : 'Tham gia ngay'}</button>{!register && !recovery && <> · <button onClick={() => onMode('recovery')}>Quên mật khẩu</button></>}</div>}{(verify || recoveryVerify || recoveryReset) && <div className="auth-switch"><button onClick={() => onMode('login')}>← Quay lại đăng nhập</button></div>}<div className="auth-note"><Shield size={14}/> Phiên đăng nhập được bảo vệ an toàn.</div></section></div>;
}

function Composer({ categories, busy, onClose, onSubmit }) {
  const [title, setTitle] = useState(''); const [body, setBody] = useState(''); const [category, setCategory] = useState(categories[0]?.id || ''); const [tags, setTags] = useState(''); const [file, setFile] = useState(null);
  const submit = (event) => { event.preventDefault(); onSubmit({ title, body, category, tags: tags.split(',').map((x) => x.trim()).filter(Boolean).slice(0, 5), file }); };
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="composer-modal"><div className="composer-head"><div><div className="eyebrow muted-eyebrow">KHÔNG GIAN CỘNG ĐỒNG</div><h2>Tạo bài viết mới</h2></div><button className="modal-close" onClick={onClose}><X size={19}/></button></div><form onSubmit={submit} className="composer-form"><label>Danh mục<select value={category} onChange={(e) => setCategory(e.target.value)} required><option value="" disabled>Chọn danh mục</option>{categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>Tiêu đề<input value={title} onChange={(e) => setTitle(e.target.value)} minLength="10" maxLength="150" placeholder="Bạn muốn thảo luận điều gì?" required/></label><label>Nội dung<textarea value={body} onChange={(e) => setBody(e.target.value)} minLength="20" rows="8" placeholder="Thêm bối cảnh, chi tiết hoặc câu hỏi của bạn..." required/></label><label>Tags, phân cách bằng dấu phẩy<input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="react, api"/></label><label>Ảnh đính kèm (JPG/PNG/WebP, tối đa 2MB)<input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => setFile(e.target.files?.[0] || null)}/></label><div className="composer-footer"><span>{title.length}/150 ký tự · Tối đa 5 tags</span><button className="button button-primary" disabled={busy || !category}><Send size={16}/>{busy ? 'ĐANG ĐĂNG...' : 'Đăng bài viết'}</button></div></form></section></div>;
}

function PublicProfileDialog({ profile, onClose }) {
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="auth-modal"><button className="modal-close" onClick={onClose}><X size={19}/></button><div className="profile-hero"><span className="avatar large">{profile.avatar_url ? <img src={profile.avatar_url} alt=""/> : profile.username?.[0]?.toUpperCase()}</span><div><div className="eyebrow muted-eyebrow">HỒ SƠ CỘNG ĐỒNG</div><h2>{profile.display_name || profile.username}</h2><span className="role-pill">{profile.role}</span></div></div><p className="modal-description">{profile.bio || 'Thành viên chưa thêm phần giới thiệu.'}</p><div className="reputation-score"><strong>{profile.reputation ?? 0}</strong><span>điểm uy tín</span></div></section></div>;
}

createRoot(document.getElementById('root')).render(<React.StrictMode><App/></React.StrictMode>);
