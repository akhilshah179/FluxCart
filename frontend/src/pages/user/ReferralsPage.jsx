import React, { useEffect, useState } from 'react';
import { Gift, Copy, Check, Wallet, Users, Clock, Award, Loader2, ArrowRight } from 'lucide-react';
import toast from 'react-hot-toast';
import { referralService } from '../../services/api';
import { formatPrice } from '../../utils/format';

const ReferralsPage = () => {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [copiedCode, setCopiedCode] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [applyCode, setApplyCode] = useState('');
  const [applying, setApplying] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const res = await referralService.getMyReferrals();
      setData(res);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load referral dashboard.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const copyText = async (text, type) => {
    try {
      await navigator.clipboard.writeText(text);
      if (type === 'code') {
        setCopiedCode(true);
        setTimeout(() => setCopiedCode(false), 2000);
      } else {
        setCopiedLink(true);
        setTimeout(() => setCopiedLink(false), 2000);
      }
      toast.success(type === 'code' ? 'Referral code copied!' : 'Referral link copied!');
    } catch {
      toast.error('Could not copy automatically. Please select and copy manually.');
    }
  };

  const handleApplyCode = async (e) => {
    e.preventDefault();
    if (!applyCode.trim()) return;
    setApplying(true);
    try {
      const res = await referralService.applyReferral(applyCode.trim().toUpperCase());
      toast.success(res.message || 'Referral code applied!');
      setApplyCode('');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not apply referral code.');
    } finally {
      setApplying(false);
    }
  };

  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '60vh', gap: '10px' }}>
        <Loader2 className="animate-spin" size={32} color="#f59e0b" />
        <span style={{ color: '#64748b', fontWeight: 600 }}>Loading referral rewards...</span>
      </div>
    );
  }

  if (!data) {
    return (
      <div style={{ maxWidth: '800px', margin: '3rem auto', padding: '2rem', textAlign: 'center' }}>
        <h2>Unable to load referrals</h2>
        <button type="button" onClick={loadData} className="btn-primary" style={{ marginTop: '1rem' }}>
          Retry
        </button>
      </div>
    );
  }

  return (
    <div style={{ maxWidth: '1100px', margin: '2rem auto', padding: '0 1.25rem 3rem' }}>
      {/* Hero Banner */}
      <div
        style={{
          background: 'linear-gradient(135deg, #0f172a 0%, #1e293b 60%, #334155 100%)',
          color: '#fff',
          borderRadius: '20px',
          padding: '2.25rem',
          marginBottom: '1.75rem',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: '1.5rem',
          flexWrap: 'wrap',
        }}
      >
        <div style={{ maxWidth: '580px' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', background: 'rgba(245,158,11,0.2)', color: '#fbbf24', padding: '4px 12px', borderRadius: '999px', fontSize: '0.78rem', fontWeight: 800, marginBottom: '0.75rem' }}>
            <Gift size={14} /> FluxCart Referral Rewards
          </div>
          <h1 style={{ margin: '0 0 0.5rem', fontSize: '1.85rem', fontWeight: 900 }}>
            Invite friends & earn {formatPrice(data.reward_per_referral)} each
          </h1>
          <p style={{ margin: 0, color: '#cbd5e1', fontSize: '0.94rem', lineHeight: 1.5 }}>
            Share your unique referral link. When a friend joins and completes an order of{' '}
            <strong style={{ color: '#fff' }}>{formatPrice(data.qualifying_order_min)}+</strong>, your wallet is automatically credited.
          </p>
        </div>

        <div style={{ background: 'rgba(255,255,255,0.08)', border: '1px solid rgba(255,255,255,0.16)', borderRadius: '16px', padding: '1.25rem 1.5rem', minWidth: '240px' }}>
          <div style={{ fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.5px', color: '#cbd5e1', fontWeight: 700, marginBottom: '0.4rem' }}>
            Your Referral Code
          </div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', marginBottom: '0.85rem' }}>
            <span style={{ fontSize: '1.45rem', fontWeight: 900, letterSpacing: '1.5px', color: '#fbbf24' }}>
              {data.referral_code}
            </span>
            <button
              type="button"
              onClick={() => copyText(data.referral_code, 'code')}
              style={{
                background: '#f59e0b',
                color: '#0f172a',
                border: 'none',
                borderRadius: '8px',
                padding: '6px 10px',
                fontWeight: 800,
                cursor: 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
                fontSize: '0.8rem',
              }}
            >
              {copiedCode ? <Check size={14} /> : <Copy size={14} />}
              {copiedCode ? 'Copied' : 'Copy'}
            </button>
          </div>
          <button
            type="button"
            onClick={() => copyText(data.referral_link, 'link')}
            style={{
              width: '100%',
              background: '#fff',
              color: '#0f172a',
              border: 'none',
              borderRadius: '10px',
              padding: '0.55rem 0.9rem',
              fontWeight: 800,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '6px',
              fontSize: '0.84rem',
            }}
          >
            {copiedLink ? <Check size={15} /> : <Copy size={15} />}
            {copiedLink ? 'Link Copied!' : 'Copy Shareable Link'}
          </button>
        </div>
      </div>

      {/* Stats Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1.75rem' }}>
        {[
          { label: 'Wallet Balance', value: formatPrice(data.wallet_balance), icon: Wallet, color: '#059669', bg: '#d1fae5' },
          { label: 'Total Referrals', value: data.total_referrals, icon: Users, color: '#2563eb', bg: '#dbeafe' },
          { label: 'Rewarded', value: data.rewarded_referrals, icon: Award, color: '#7c3aed', bg: '#ede9fe' },
          { label: 'Pending', value: data.pending_referrals, icon: Clock, color: '#d97706', bg: '#fef3c7' },
        ].map((card) => (
          <div
            key={card.label}
            style={{
              background: '#fff',
              borderRadius: '14px',
              border: '1px solid #e2e8f0',
              padding: '1.25rem',
              display: 'flex',
              alignItems: 'center',
              gap: '1rem',
            }}
          >
            <div style={{ width: '44px', height: '44px', borderRadius: '12px', background: card.bg, color: card.color, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <card.icon size={22} />
            </div>
            <div>
              <div style={{ fontSize: '0.78rem', color: '#64748b', fontWeight: 700 }}>{card.label}</div>
              <div style={{ fontSize: '1.35rem', fontWeight: 900, color: '#0f172a' }}>{card.value}</div>
            </div>
          </div>
        ))}
      </div>

      {/* Apply Referral Code Box */}
      <div style={{ background: '#fff', borderRadius: '16px', border: '1px solid #e2e8f0', padding: '1.5rem', marginBottom: '1.75rem' }}>
        <h3 style={{ margin: '0 0 0.35rem', fontSize: '1.05rem', fontWeight: 800, color: '#0f172a' }}>
          Have a friend&apos;s referral code?
        </h3>
        <p style={{ margin: '0 0 1rem', fontSize: '0.85rem', color: '#64748b' }}>
          Enter it below before placing your qualifying order to unlock bonus credits. Self-referrals and duplicate claims are blocked automatically.
        </p>
        <form onSubmit={handleApplyCode} style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
          <input
            type="text"
            value={applyCode}
            onChange={(e) => setApplyCode(e.target.value.toUpperCase())}
            placeholder="e.g. FX9A2B4C"
            style={{
              flex: '1 1 220px',
              padding: '0.65rem 0.9rem',
              borderRadius: '10px',
              border: '1px solid #cbd5e1',
              fontSize: '0.92rem',
              fontWeight: 700,
              letterSpacing: '0.5px',
            }}
          />
          <button
            type="submit"
            disabled={applying || !applyCode.trim()}
            style={{
              background: '#f59e0b',
              color: '#0f172a',
              border: 'none',
              borderRadius: '10px',
              padding: '0.65rem 1.25rem',
              fontWeight: 800,
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              opacity: applying || !applyCode.trim() ? 0.65 : 1,
            }}
          >
            {applying ? 'Applying...' : 'Apply Code'} <ArrowRight size={16} />
          </button>
        </form>
      </div>

      {/* History & Transactions */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1.25rem' }}>
        <div style={{ background: '#fff', borderRadius: '16px', border: '1px solid #e2e8f0', padding: '1.5rem' }}>
          <h3 style={{ margin: '0 0 1rem', fontSize: '1.05rem', fontWeight: 800, color: '#0f172a' }}>
            Referral History
          </h3>
          {data.referrals.length === 0 ? (
            <p style={{ color: '#64748b', fontSize: '0.88rem' }}>
              No referrals yet. Share your link to start earning rewards!
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
              {data.referrals.map((ref) => (
                <div
                  key={ref.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '0.75rem',
                    borderRadius: '10px',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: '0.88rem', color: '#0f172a' }}>{ref.referee_email}</div>
                    <div style={{ fontSize: '0.76rem', color: '#64748b' }}>
                      {new Date(ref.created_at).toLocaleDateString()}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    <span
                      style={{
                        display: 'inline-block',
                        padding: '2px 8px',
                        borderRadius: '999px',
                        fontSize: '0.72rem',
                        fontWeight: 800,
                        textTransform: 'uppercase',
                        background: ref.status === 'rewarded' ? '#d1fae5' : '#fef3c7',
                        color: ref.status === 'rewarded' ? '#065f46' : '#92400e',
                      }}
                    >
                      {ref.status}
                    </span>
                    {ref.reward_amount > 0 && (
                      <div style={{ fontSize: '0.8rem', fontWeight: 800, color: '#059669', marginTop: '2px' }}>
                        +{formatPrice(ref.reward_amount)}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div style={{ background: '#fff', borderRadius: '16px', border: '1px solid #e2e8f0', padding: '1.5rem' }}>
          <h3 style={{ margin: '0 0 1rem', fontSize: '1.05rem', fontWeight: 800, color: '#0f172a' }}>
            Wallet Transactions
          </h3>
          {data.transactions.length === 0 ? (
            <p style={{ color: '#64748b', fontSize: '0.88rem' }}>
              No reward transactions yet.
            </p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
              {data.transactions.map((tx) => (
                <div
                  key={tx.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '0.75rem',
                    borderRadius: '10px',
                    background: '#f8fafc',
                    border: '1px solid #e2e8f0',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: '0.86rem', color: '#0f172a' }}>
                      {tx.description || tx.tx_type}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: '#64748b' }}>
                      {new Date(tx.created_at).toLocaleDateString()}
                    </div>
                  </div>
                  <div style={{ fontWeight: 900, color: tx.amount >= 0 ? '#059669' : '#dc2626', fontSize: '0.92rem' }}>
                    {tx.amount >= 0 ? '+' : ''}
                    {formatPrice(tx.amount)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default ReferralsPage;
