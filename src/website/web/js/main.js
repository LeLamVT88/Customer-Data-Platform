import {
  onRoute, updateNavCartBadge,
  renderHomePage, renderCatalogPage, renderProductPage, renderCartPage,
  renderCheckoutPage, showStatus,
} from './catalog.js';
import { initTracker, trackPageView, trackScrollDepth, trackError } from './tracker.js';
import { renderDashboard, startAutoRefresh, stopAutoRefresh } from './dashboard.js';
import { loadCatalog, loadCart } from './store.js';
import { renderAccount, refreshCustomer } from './account.js';

// Khởi tạo Snowplow tracker trước khi gửi bất kỳ event nào.
try {
  initTracker();
} catch (err) {
  console.error('Snowplow tracker init failed:', err);
  showStatus('Không khởi tạo được Snowplow tracker: ' + (err.message || err), true);
}
await loadCatalog().catch(err => {
  console.error('Catalog load failed:', err);
  showStatus('Tải danh mục thất bại: ' + (err.message || err), true);
});
await refreshCustomer();
loadCart();
updateNavCartBadge();

// Lỗi JS phía client cũng là một nguồn dữ liệu hành vi — gửi về
// Snowplow theo schema com.cdp.demo/error/jsonschema/1-0-0.
window.addEventListener('error', e => {
  trackError(e.message || 'Unknown error', e.error && e.error.stack);
});
window.addEventListener('unhandledrejection', e => {
  const reason = e.reason || {};
  trackError(String(reason.message || reason), reason.stack);
});

function setActiveLink(route) {
  document.querySelectorAll('.nav-link').forEach(a => {
    a.classList.toggle('active', a.dataset.page === route);
  });
}

const ROUTES = {
  home: { title: 'Trang chủ', render: () => renderHomePage('home-content') },
  catalog: { title: 'Danh mục sản phẩm', render: () => renderCatalogPage('catalog-content') },
  product: { title: 'Chi tiết sản phẩm', render: () => renderProductPage('product-detail') },
  cart: { title: 'Giỏ hàng', render: () => renderCartPage('cart-content') },
  checkout: { title: 'Thanh toán', render: () => renderCheckoutPage('checkout-content') },
  dashboard: { title: 'Dashboard', render: renderDashboard },
  account: { title: 'Tài khoản', render: () => renderAccount('account-content') },
};

async function router() {
  const requested = location.hash.slice(1).split('?', 1)[0];
  const route = Object.hasOwn(ROUTES, requested) ? requested : 'home';
  const { render, title } = ROUTES[route];
  setActiveLink(route);
  if (route !== 'dashboard') stopAutoRefresh();

  for (const page of document.querySelectorAll('.page')) {
    page.classList.toggle('active', page.id === `page-${route}`);
  }
  await render();
  if (route === 'dashboard') startAutoRefresh();
  trackPageView(route === 'home' ? '/' : `/${route}`, title);
}

// ── Snowplow: scroll_depth ─────────────────────────────────────────────
// Gửi một event cho mỗi mốc 25% / 50% / 75% / 100% đã cuộn.
const scrollMilestones = new Set();
let scrollTimer = null;

function onScroll() {
  const doc = document.documentElement;
  const total = (doc.scrollHeight || 0) - window.innerHeight;
  if (total <= 0) return;
  const percent = Math.min(100, Math.round((window.scrollY / total) * 100));
  for (const milestone of [25, 50, 75, 100]) {
    if (percent >= milestone && !scrollMilestones.has(milestone)) {
      scrollMilestones.add(milestone);
      trackScrollDepth(milestone);
    }
  }
}

window.addEventListener('scroll', () => {
  clearTimeout(scrollTimer);
  scrollTimer = setTimeout(onScroll, 150);
}, { passive: true });

onRoute(router);
