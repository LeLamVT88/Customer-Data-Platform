import { api } from './api.js';

let _catalog = null;
let _cart = [];
let _recentlyViewed = [];      // [{product_id, brand, price, image_url, category_id}]
let _lastBrowsedCategory = null;

/** Maximum recently-viewed products to keep in localStorage */
const MAX_RECENT = 8;

// ── Catalog loading ─────────────────────────────────────────────────────────

export async function loadCatalog() {
  if (_catalog) return _catalog;
  try {
    _catalog = await api('/api/catalog');
  } catch {
    const response = await fetch('/catalog.products.json');
    if (!response.ok) throw new Error(`Không tải được danh mục (HTTP ${response.status}).`);
    _catalog = await response.json();
  }
  return _catalog;
}

export function getProduct(id) {
  return (_catalog || []).find(p => p.product_id === id);
}

export function getProducts(category = null) {
  if (!category) return _catalog || [];
  return (_catalog || []).filter(p => p.category_id.startsWith(category));
}

export function getCategories() {
  return [...new Set(getProducts().map(product => product.category_id.split('.')[0]))];
}

// ── Recently Viewed ─────────────────────────────────────────────────────────

export function addToRecentlyViewed(product) {
  const existing = _recentlyViewed.findIndex(p => p.product_id === product.product_id);
  if (existing !== -1) _recentlyViewed.splice(existing, 1);
  _recentlyViewed.unshift({
    product_id: product.product_id,
    brand: product.brand,
    price: product.price,
    image_url: product.image_url,
    category_id: product.category_id,
  });
  if (_recentlyViewed.length > MAX_RECENT) _recentlyViewed.pop();
  try {
    localStorage.setItem('cdp_demo_recent', JSON.stringify(_recentlyViewed));
  } catch (_) {}
  _lastBrowsedCategory = product.category_id.split('.')[0];
  try {
    localStorage.setItem('cdp_demo_last_cat', _lastBrowsedCategory);
  } catch (_) {}
}

export function getRecentlyViewed() {
  if (_recentlyViewed.length > 0) return _recentlyViewed;
  try {
    const saved = localStorage.getItem('cdp_demo_recent');
    if (saved) _recentlyViewed = JSON.parse(saved);
  } catch (_) {}
  return _recentlyViewed;
}

export function getLastBrowsedCategory() {
  if (_lastBrowsedCategory) return _lastBrowsedCategory;
  try {
    _lastBrowsedCategory = localStorage.getItem('cdp_demo_last_cat') || null;
  } catch (_) {}
  return _lastBrowsedCategory;
}

/** Products "you might also like" — same category, not recently viewed */
export function getRecommendations(n = 4) {
  const recentIds = new Set(getRecentlyViewed().map(product => product.product_id));
  const cat = getLastBrowsedCategory();
  const candidates = (_catalog || []).filter(p => {
    if (recentIds.has(p.product_id)) return false;
    if (cat) return p.category_id.startsWith(cat);
    return true;
  });
  // Shuffle and pick top n
  for (let i = candidates.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [candidates[i], candidates[j]] = [candidates[j], candidates[i]];
  }
  return candidates.slice(0, n);
}

// ── Cart ───────────────────────────────────────────────────────────────────

export function getCart() { return [..._cart]; }

export function addToCart(product, qty = 1) {
  const existing = _cart.find(i => i.product_id === product.product_id);
  if (existing) {
    existing.quantity += qty;
  } else {
    _cart.push({ ...product, quantity: qty });
  }
  saveCart();
}

export function setCartQuantity(productId, quantity) {
  const item = _cart.find(product => product.product_id === productId);
  if (!item) return null;
  item.quantity = quantity;
  saveCart();
  return item;
}

export function removeFromCart(productId) {
  _cart = _cart.filter(i => i.product_id !== productId);
  saveCart();
}

export function clearCart() {
  _cart = [];
  saveCart();
}

export function cartTotal() {
  return _cart.reduce((sum, item) => sum + parseFloat(item.price) * item.quantity, 0);
}

export function cartCount() {
  return _cart.reduce((sum, item) => sum + item.quantity, 0);
}

function saveCart() {
  try { localStorage.setItem('cdp_demo_cart', JSON.stringify(_cart)); } catch (_) {}
}

export function loadCart() {
  try {
    const saved = localStorage.getItem('cdp_demo_cart');
    if (saved) _cart = JSON.parse(saved);
  } catch (_) { _cart = []; }
}
