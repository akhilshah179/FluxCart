import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';

const api = axios.create({
  baseURL: API_BASE,
  timeout: 15000,
});

// Attach access token to every outgoing request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Single-flight refresh token handling
let refreshPromise = null;

const clearAuthStorage = () => {
  localStorage.removeItem('token');
  localStorage.removeItem('refreshToken');
  localStorage.removeItem('userId');
  window.dispatchEvent(new Event('auth:expired'));
};

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;
    const status = error.response?.status;
    const url = originalRequest?.url || '';
    const isAuthEndpoint =
      url.includes('/auth/login') ||
      url.includes('/auth/google') ||
      url.includes('/auth/register') ||
      url.includes('/auth/refresh') ||
      url.includes('/auth/logout');

    if (status === 401 && !isAuthEndpoint && originalRequest && !originalRequest._retry) {
      const refreshToken = localStorage.getItem('refreshToken');
      if (refreshToken) {
        originalRequest._retry = true;
        try {
          if (!refreshPromise) {
            refreshPromise = axios
              .post(`${API_BASE}/auth/refresh`, { refresh_token: refreshToken })
              .then((res) => res.data)
              .finally(() => {
                refreshPromise = null;
              });
          }
          const tokens = await refreshPromise;
          if (tokens?.access_token) {
            localStorage.setItem('token', tokens.access_token);
            if (tokens.refresh_token) {
              localStorage.setItem('refreshToken', tokens.refresh_token);
            }
            originalRequest.headers.Authorization = `Bearer ${tokens.access_token}`;
            return api(originalRequest);
          }
        } catch {
          clearAuthStorage();
          return Promise.reject(error);
        }
      } else {
        clearAuthStorage();
      }
    }
    return Promise.reject(error);
  }
);

export const authService = {
  login: async (credentials) => {
    const params = new URLSearchParams();
    params.append('username', credentials.email.trim().toLowerCase());
    params.append('password', credentials.password);
    const response = await api.post('/auth/login', params, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    });
    return response.data;
  },
  register: async (userData) => {
    const response = await api.post('/auth/register', userData);
    return response.data;
  },
  googleLogin: async (credential) => {
    const response = await api.post('/auth/google', { id_token: credential });
    return response.data;
  },
  logout: async (refreshToken) => {
    try {
      await api.post('/auth/logout', { refresh_token: refreshToken || null });
    } catch {
      // Ignore network errors during logout; client storage is cleared regardless
    }
  },
};

export const productService = {
  getProducts: async ({ category, subcategory, brand, search, min_price, max_price, sort, offset, limit } = {}) => {
    const params = {};
    if (category) params.category = category;
    if (subcategory) params.subcategory = subcategory;
    if (brand) params.brand = brand;
    if (search) params.search = search;
    if (min_price !== undefined && min_price !== '') params.min_price = min_price;
    if (max_price !== undefined && max_price !== '') params.max_price = max_price;
    if (sort) params.sort = sort;
    if (offset !== undefined) params.offset = offset;
    if (limit !== undefined) params.limit = limit;
    const response = await api.get('/products/', { params });
    return response.data;
  },
  getProduct: async (id) => {
    const response = await api.get(`/products/${id}`);
    return response.data;
  },
  getRelated: async (id, limit = 8) => {
    const response = await api.get(`/products/${id}/related`, { params: { limit } });
    return response.data;
  },
  getCategories: async () => {
    const response = await api.get('/products/categories');
    return response.data;
  },
  getProductsByCategory: async (categoryName) => {
    const response = await api.get(`/products/category/${encodeURIComponent(categoryName)}`);
    return response.data;
  },
  getSuggestions: async (q) => {
    const response = await api.get('/products/suggestions', { params: { q } });
    return response.data;
  },
  recordClick: async (id) => {
    const response = await api.post(`/products/${id}/click`);
    return response.data;
  },
  getReviews: async (id) => {
    const response = await api.get(`/products/${id}/reviews`);
    return response.data;
  },
  submitReview: async (id, reviewData) => {
    const response = await api.post(`/products/${id}/reviews`, reviewData);
    return response.data;
  },
};

export const dealsService = {
  getDeals: async () => {
    const response = await api.get('/deals/');
    return response.data;
  },
  createDeal: async (data) => {
    const response = await api.post('/deals/create', data);
    return response.data;
  },
};

export const sellerService = {
  registerSeller: async (data) => {
    const response = await api.post('/seller/register', data);
    return response.data;
  },
  getProfile: async () => {
    const response = await api.get('/seller/me');
    return response.data;
  },
  getSellerProducts: async () => {
    const response = await api.get('/seller/products');
    return response.data;
  },
  getOrders: async () => {
    const response = await api.get('/seller/orders');
    return response.data;
  },
  createProduct: async (productData) => {
    const response = await api.post('/seller/products', productData);
    return response.data;
  },
  updateProduct: async (id, { base_price, stock }) => {
    const params = {};
    if (base_price !== undefined) params.base_price = base_price;
    if (stock !== undefined) params.stock = stock;
    const response = await api.put(`/seller/products/${id}`, null, { params });
    return response.data;
  },
  deleteProduct: async (id) => {
    const response = await api.delete(`/seller/products/${id}`);
    return response.data;
  },
  getAnalytics: async () => {
    const response = await api.get('/seller/analytics');
    return response.data;
  },
};

export const supportService = {
  getFaqs: async () => {
    const response = await api.get('/support/faqs');
    return response.data;
  },
  getTickets: async () => {
    const response = await api.get('/support/tickets');
    return response.data;
  },
  createTicket: async (ticketData) => {
    const response = await api.post('/support/tickets', ticketData);
    return response.data;
  },
};

export const userService = {
  getProfile: async () => {
    const response = await api.get('/user/profile');
    return response.data;
  },
  getRecommendations: async () => {
    const response = await api.get('/user/recommendations');
    return response.data;
  },
  getRecentlyViewed: async () => {
    const response = await api.get('/user/recently-viewed');
    return response.data;
  },
  getBuyAgain: async () => {
    const response = await api.get('/user/buy-again');
    return response.data;
  },
};

export const referralService = {
  getMyReferrals: async () => {
    const response = await api.get('/referrals/me');
    return response.data;
  },
  applyReferral: async (referralCode) => {
    const response = await api.post('/referrals/apply', { referral_code: referralCode });
    return response.data;
  },
};

const getUserId = () => parseInt(localStorage.getItem('userId') || '0', 10);

export const cartService = {
  getCart: async () => {
    if (!localStorage.getItem('token')) {
      return { items: [], grand_total: 0 };
    }
    try {
      const response = await api.get('/cart/');
      return response.data || { items: [], grand_total: 0 };
    } catch (err) {
      if (err.response?.status === 401) {
        return { items: [], grand_total: 0 };
      }
      throw err;
    }
  },
  addToCart: async (productId, quantity = 1, variantId = null) => {
    const response = await api.post('/cart/items', {
      product_id: productId,
      quantity,
      variant_id: variantId || null,
    });
    return response.data;
  },
  updateQuantity: async (productId, quantity) => {
    const userId = getUserId();
    const response = await api.post(
      `/cart/update/${userId}?product_id=${productId}&quantity=${quantity}`
    );
    return response.data;
  },
  removeFromCart: async (productId) => {
    const userId = getUserId();
    const response = await api.delete(`/cart/remove/${userId}/${productId}`);
    return response.data;
  },
  checkout: async (addressId, idempotencyKey = null) => {
    const response = await api.post('/orders/', {
      address_id: addressId,
      idempotency_key: idempotencyKey || undefined,
    });
    return response.data;
  },
};

export const adminService = {
  getStats: async ({ skip = 0, limit = 200, search = '' } = {}) => {
    const params = { skip, limit };
    if (search) params.search = search;
    const response = await api.get('/admin/dashboard/stats', { params });
    return response.data;
  },
  getOverview: async () => {
    const response = await api.get('/admin/analytics/overview');
    return response.data;
  },
  getTrends: async () => {
    const response = await api.get('/admin/analytics/trends');
    return response.data;
  },
  getTraffic: async () => {
    const response = await api.get('/admin/analytics/traffic');
    return response.data;
  },
  explainPricing: async (id) => {
    const response = await api.get(`/admin/pricing/explain/${id}`);
    return response.data;
  },
  recalculatePrices: async () => {
    const response = await api.post('/admin/pricing/recalculate');
    return response.data;
  },
  restockSingle: async (id) => {
    const response = await api.post(`/admin/inventory/restock/${id}`);
    return response.data;
  },
  overridePrice: async (id, new_price) => {
    const response = await api.post(`/admin/pricing/override/${id}?new_price=${new_price}`);
    return response.data;
  },
  restockInventory: async () => {
    const response = await api.post('/admin/inventory/restock');
    return response.data;
  },
  getInventoryStatus: async () => {
    const response = await api.get('/admin/inventory/status');
    return response.data;
  },
  getPendingProducts: async () => {
    const response = await api.get('/admin/products/pending');
    return response.data;
  },
  updateProductStatus: async (productId, statusVal) => {
    const response = await api.put(`/admin/products/${productId}/status?status_val=${encodeURIComponent(statusVal)}`);
    return response.data;
  },
  getUsers: async ({ skip = 0, limit = 100 } = {}) => {
    const response = await api.get('/admin/users', { params: { skip, limit } });
    return response.data;
  },
  updateUserRole: async (userId, newRole) => {
    const response = await api.post(`/admin/users/${userId}/role?new_role=${encodeURIComponent(newRole)}`);
    return response.data;
  },
  getOrders: async ({ skip = 0, limit = 50 } = {}) => {
    const response = await api.get('/admin/orders', { params: { skip, limit } });
    return response.data;
  },
  updateOrderStatus: async (orderId, status) => {
    const response = await api.put(`/admin/orders/${orderId}/status?status_val=${encodeURIComponent(status)}`);
    return response.data;
  },
};

export const orderService = {
  buyNow: async ({ product_id, variant_id, quantity, address_id, idempotency_key }) => {
    const response = await api.post('/orders/buy-now', {
      product_id,
      variant_id: variant_id || null,
      quantity: quantity || 1,
      address_id,
      idempotency_key: idempotency_key || undefined,
    });
    return response.data;
  },
  createOrder: async (addressId, idempotencyKey = null) => {
    const response = await api.post('/orders/', {
      address_id: addressId,
      idempotency_key: idempotencyKey || undefined,
    });
    return response.data;
  },
  getOrders: async () => {
    const response = await api.get('/orders/');
    return response.data;
  },
  getAnalytics: async (userId) => {
    const response = await api.get(`/user/analytics/${userId}`);
    return response.data;
  },
  getOrderDetail: async (orderId) => {
    const response = await api.get(`/orders/${orderId}`);
    return response.data;
  },
  cancelOrder: async (orderId) => {
    const response = await api.put(`/orders/${orderId}/cancel`);
    return response.data;
  },
  downloadInvoice: async (orderId) => {
    const token = localStorage.getItem('token');
    const res = await fetch(`${API_BASE}/order/invoice/${orderId}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      let msg = 'Failed to download invoice';
      try {
        const j = await res.json();
        msg = j.detail || msg;
      } catch {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `invoice_${orderId}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },
};

export const addressService = {
  getAddresses: async () => {
    const response = await api.get('/users/me/addresses');
    return response.data;
  },
  addAddress: async (data) => {
    const response = await api.post('/users/me/addresses', data);
    return response.data;
  },
  updateAddress: async (id, data) => {
    const response = await api.put(`/users/me/addresses/${id}`, data);
    return response.data;
  },
  deleteAddress: async (id) => {
    const response = await api.delete(`/users/me/addresses/${id}`);
    return response.data;
  },
};

export const wishlistService = {
  getWishlist: async (userId) => {
    const response = await api.get(`/user/wishlist/${userId}`);
    return response.data;
  },
  addToWishlist: async (userId, productId) => {
    const response = await api.post('/user/wishlist/add', { user_id: userId, product_id: productId });
    return response.data;
  },
  removeFromWishlist: async (userId, productId) => {
    const response = await api.delete(`/user/wishlist/remove/${userId}/${productId}`);
    return response.data;
  },
};

export const profileService = {
  updateProfile: async (data) => {
    const response = await api.put('/user/profile/update', data);
    return response.data;
  },
};

export default api;
