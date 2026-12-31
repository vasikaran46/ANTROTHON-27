/**
 * ANTROTHON'27 - ADMIN DASHBOARD SCRIPT (Cloudflare Pages -> Render Backend)
 */

let registrationsData = {};
let dashboardConfig = {
  minTeamMembers: 3,
  maxTeamMembers: 4,
  registrationFeeInr: 0,
  isFreeRegistration: true
};

function isSafeUrl(url) {
  if (!url || typeof url !== 'string') return false;
  const trimmed = url.trim();
  return trimmed.startsWith('/') || /^https?:\/\//i.test(trimmed);
}

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function redirectToLogin() {
  if (window.AntrothonAPI) window.AntrothonAPI.clearAdminToken();
  window.location.href = '/admin/login';
}

function setTextById(id, val) {
  const el = document.getElementById(id);
  if (el) el.textContent = val !== undefined && val !== null ? val : '-';
}

async function loadAdminDashboard() {
  if (!window.AntrothonAPI || !window.AntrothonAPI.getAdminToken()) {
    redirectToLogin();
    return;
  }

  const tbody = document.getElementById('admin-registrations-tbody');
  if (tbody) {
    tbody.innerHTML = '<tr><td colspan="11" style="text-align:center; padding:36px; color:var(--term-steel); font-family:var(--font-tactical);">Loading live registration records from backend...</td></tr>';
  }

  try {
    const queryStr = window.location.search || '';
    const res = await window.AntrothonAPI.fetch(`/api/admin/dashboard${queryStr}`);
    if (res.status === 401) {
      redirectToLogin();
      return;
    }
    const data = await res.json();
    if (!res.ok || !data.success) {
      throw new Error(data.detail || data.message || `HTTP ${res.status}`);
    }

    registrationsData = data.registrations_dict || {};
    if (data.config) {
      dashboardConfig = {
        minTeamMembers: data.config.min_team_members || 3,
        maxTeamMembers: data.config.max_team_members || 4,
        registrationFeeInr: typeof data.config.registration_fee_inr === 'number' ? data.config.registration_fee_inr : 0,
        isFreeRegistration: !!data.config.is_free_registration
      };
    }

    renderDashboardMetrics(data);
    renderActivityMonitor(data);
    renderToolbarFilters(data);
    renderRegistrationsTable(data.registrations || []);
  } catch (err) {
    console.error('Dashboard load error:', err);
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="11" style="text-align:center; padding:36px; color:var(--term-red);">Failed to connect to Render backend (${escapeHtml(err.message || 'Network error')}). If the free Render instance was sleeping, wait 30 seconds and click refresh.</td></tr>`;
    }
  }
}

function renderDashboardMetrics(data) {
  setTextById('metric-total-teams', data.total_teams ?? 0);
  const subEl = document.getElementById('metric-total-sub');
  if (subEl) {
    if (data.free_teams && data.paid_teams) {
      subEl.innerHTML = `${Number(data.paid_teams)} Paid &bull; ${Number(data.free_teams)} Free`;
    } else if (dashboardConfig.isFreeRegistration) {
      subEl.textContent = `${Number(data.completed_teams || 0)} Confirmed Free Entries`;
    } else {
      subEl.textContent = `${Number(data.paid_teams || 0)} Paid Teams`;
    }
  }

  const quota = Number(data.total_finalists_quota || 30);
  const finalists = Number(data.finalist_teams || 0);
  setTextById('metric-finalists-target', `Target: ${quota}`);
  setTextById('metric-finalists-count', finalists);
  setTextById('metric-finalists-quota-max', `/ ${quota}`);
  const bar = document.getElementById('metric-quota-bar');
  if (bar) {
    const pct = quota > 0 ? Math.min(100, Math.round((finalists / quota) * 100)) : 0;
    bar.style.width = `${pct}%`;
  }

  setTextById('metric-participants', data.total_participants ?? 0);
  setTextById('metric-revenue', `₹${Number(data.total_revenue_inr || 0)}`);
  setTextById('metric-pending-reviews', data.pending_reviews_teams ?? 0);
  const pendingSub = document.getElementById('metric-pending-sub');
  if (pendingSub) {
    pendingSub.innerHTML = `${Number(data.submitted_teams || 0)} Submitted &bull; ${Number(data.under_review_teams || 0)} In Review`;
  }

  const updateFinalistOpt = (selId) => {
    const sel = document.getElementById(selId);
    if (!sel) return;
    const opt = sel.querySelector('option[value="shortlisted_finalist"]');
    if (opt) opt.textContent = `Shortlisted Finalist (Top ${quota})`;
  };
  updateFinalistOpt('dos-status-select');
  updateFinalistOpt('edit-status');

  const amtEl = document.getElementById('edit-amount-paid');
  if (amtEl && !amtEl.value) {
    amtEl.value = String(dashboardConfig.registrationFeeInr);
  }
}

function renderActivityMonitor(data) {
  const rowEl = document.getElementById('monitor-period-row');
  if (rowEl) {
    const todayActive = data.selected_date_range === 'today' ? ' active' : '';
    const weekActive = data.selected_date_range === 'last7days' ? ' active' : '';
    rowEl.innerHTML = `
      <a href="/admin?date_range=today" class="monitor-chip${todayActive}">
        Today (${escapeHtml(data.today_date_label || '')}): <strong>${Number(data.today_registrations_count || 0)}</strong>
      </a>
      <a href="/admin?date_range=last7days" class="monitor-chip${weekActive}">
        Last 7 Days: <strong>${Number(data.week_registrations_count || 0)}</strong>
      </a>
    `;
  }

  const latestWrap = document.getElementById('monitor-latest-wrapper');
  if (latestWrap) {
    const latest = data.latest_registration;
    if (latest) {
      latestWrap.innerHTML = `
        <button type="button" class="monitor-latest-btn" onclick="openDossier(${Number(latest.id)})" title="Open team details">
          <strong style="color:#fff;">${escapeHtml(latest.team_name)}</strong>
          <span style="color:var(--term-red); font-family:var(--font-tactical);">(${escapeHtml(latest.team_code)})</span>
          <span class="monitor-latest-time">${escapeHtml(latest.registered_at_ist || '-')}</span>
        </button>
      `;
    } else {
      latestWrap.innerHTML = '<div style="font-size:12px; color:var(--term-steel); font-family:var(--font-tactical);">No registrations recorded yet.</div>';
    }
  }

  const dailyBlock = document.getElementById('monitor-daily-block');
  const dailyRow = document.getElementById('monitor-daily-row');
  const timeline = data.daily_timeline || [];
  if (dailyBlock && dailyRow) {
    if (timeline.length > 0) {
      dailyBlock.style.display = 'block';
      dailyRow.innerHTML = timeline.map(day => {
        const activeCls = data.selected_reg_date === day.iso ? ' active' : '';
        return `<a href="/admin?reg_date=${encodeURIComponent(day.iso)}" class="monitor-chip${activeCls}" title="View registrations on ${escapeHtml(day.label)}">${escapeHtml(day.short_label)}: <strong>${Number(day.count)}</strong></a>`;
      }).join('');
    } else {
      dailyBlock.style.display = 'none';
    }
  }
}

function renderToolbarFilters(data) {
  const form = document.getElementById('admin-filter-form');
  if (!form) return;

  const searchInput = form.querySelector('input[name="search"]');
  if (searchInput) searchInput.value = data.search_term || '';

  const trackSelect = form.querySelector('select[name="track"]');
  if (trackSelect) {
    const t1 = trackSelect.querySelector('option[value="Track 1: Human Safety, Rights & Empowerment"]');
    const t2 = trackSelect.querySelector('option[value="Track 2: Health, Education & Digital Innovation"]');
    const t3 = trackSelect.querySelector('option[value="Track 3: Sustainability & Smart Communities"]');
    if (t1) t1.textContent = `Track 1: Human Safety (${Number(data.track1_count || 0)})`;
    if (t2) t2.textContent = `Track 2: Health/Education (${Number(data.track2_count || 0)})`;
    if (t3) t3.textContent = `Track 3: Sustainability (${Number(data.track3_count || 0)})`;
    trackSelect.value = data.selected_track || '';
  }

  const statusSel = form.querySelector('select[name="status_filter"]');
  if (statusSel) statusSel.value = data.selected_status || '';

  const rangeSel = form.querySelector('select[name="date_range"]');
  if (rangeSel) rangeSel.value = data.selected_date_range || '';

  const regDateIn = form.querySelector('input[name="reg_date"]');
  if (regDateIn) regDateIn.value = data.selected_reg_date || '';

  const sortSel = form.querySelector('select[name="sort_order"]');
  if (sortSel) sortSel.value = data.selected_sort_order || 'newest';

  const clearBtn = document.getElementById('btn-clear-filters');
  if (clearBtn) {
    const hasFilter = !!(
      data.search_term || data.selected_track || data.selected_status ||
      data.selected_reg_date || data.selected_date_range || data.selected_sort_order === 'oldest'
    );
    clearBtn.style.display = hasFilter ? 'inline-flex' : 'none';
  }

  setTextById('audit-history-btn-label', `View Edit History (${Number(data.total_audits || 0)})`);
}

function renderRegistrationsTable(rows) {
  const tbody = document.getElementById('admin-registrations-tbody');
  if (!tbody) return;

  if (!rows || rows.length === 0) {
    tbody.innerHTML = '<tr><td colspan="11" style="text-align:center; padding:40px; color:var(--term-steel);">No registration records found.</td></tr>';
    return;
  }

  tbody.innerHTML = rows.map((r, index) => {
    const isFree = r.payment_status === 'free' || Number(r.amount_paid || 0) === 0;
    const paymentBadge = isFree
      ? `<span class="status-badge paid">Free (&#8377;0)</span>`
      : `<span class="status-badge ${r.payment_status === 'paid' ? 'paid' : 'pending'}">${escapeHtml((r.payment_status || 'pending').replace(/^\w/, c => c.toUpperCase()))} (&#8377;${Number(r.amount_paid || 0)})</span>`;

    const utrHtml = r.razorpay_payment_id
      ? `<div style="font-size:11px; font-family:var(--font-tactical); color:var(--term-cyan); margin-top:3px;" title="UTR / Transaction ID">UTR: ${escapeHtml(r.razorpay_payment_id)}</div>`
      : '';

    const scrUrl = window.AntrothonAPI.assetUrl(r.payment_screenshot_url);
    const scrHtml = isSafeUrl(scrUrl)
      ? `<div style="margin-top:5px;"><a href="${escapeHtml(scrUrl)}" target="_blank" rel="noopener noreferrer" class="btn-cyber-outline" style="padding:2px 8px; font-size:10px; color:#00e676; border-color:rgba(0,230,118,0.5); text-decoration:none; display:inline-flex; align-items:center; gap:4px;" title="View Screenshot in Google Drive">Screenshot &#8599;</a></div>`
      : '';

    const formattedStatus = String(r.status || 'submitted').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());

    return `
      <tr>
        <td>${index + 1}</td>
        <td><strong style="color:var(--term-red); font-family:var(--font-tactical);">${escapeHtml(r.team_code)}</strong></td>
        <td><strong>${escapeHtml(r.team_name)}</strong></td>
        <td style="max-width:180px; font-size:13px; color:var(--term-steel);">${escapeHtml(r.track)}</td>
        <td>
          <strong style="color:#fff;">${escapeHtml(r.leader_name)}</strong><br>
          <small style="color:var(--term-steel);">${escapeHtml(r.leader_phone)} | ${escapeHtml(r.leader_email)}</small>
        </td>
        <td style="max-width:180px; font-size:13px;">${escapeHtml(r.college_name || r.leader_college)}</td>
        <td style="text-align:center;"><span class="term-badge" style="font-size:10px;">${Number(r.member_count || 0)}</span></td>
        <td>${paymentBadge}${utrHtml}${scrHtml}</td>
        <td><span class="status-badge ${r.status === 'shortlisted_finalist' ? 'finalist' : ''}">${escapeHtml(formattedStatus)}</span></td>
        <td style="white-space:nowrap;">
          <div style="color:#fff; font-family:var(--font-tactical); font-size:12px;">${escapeHtml(r.registered_date_ist || '-')}</div>
          <div style="color:var(--term-cyan); font-family:var(--font-tactical); font-size:11px; margin-top:2px;">${escapeHtml(r.registered_time_ist || '')}</div>
        </td>
        <td>
          <div style="display:flex; gap:6px; align-items:center;">
            <button type="button" class="btn-cyber-outline" style="padding:6px 12px; font-size:11px;" onclick="openDossier(${Number(r.id)})">View</button>
            <button type="button" class="btn-cyber-outline" style="padding:6px 12px; font-size:11px; color:var(--term-cyan); border-color:rgba(0,210,255,0.4);" onclick="openEditModal(${Number(r.id)})">Edit</button>
            <button type="button" class="btn-admin-delete" onclick="deleteRegistration(${Number(r.id)})" title="Delete registration">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

async function resolveRegistrationData(regIdOrData) {
  if (regIdOrData && typeof regIdOrData === 'object') return regIdOrData;
  const regId = parseInt(regIdOrData, 10);
  if (!regId) return null;
  if (registrationsData[regId]) return registrationsData[regId];

  try {
    const res = await window.AntrothonAPI.fetch(`/api/admin/registration/${regId}`);
    if (res.status === 401) {
      redirectToLogin();
      return null;
    }
    const data = await res.json();
    if (res.ok && data.success && data.registration) {
      registrationsData[regId] = data.registration;
      return data.registration;
    }
  } catch (err) {
    console.error('Failed to fetch registration data:', err);
  }
  return null;
}

async function openDossier(regIdOrData) {
  const modal = document.getElementById('dossier-modal');
  if (!modal) return;

  const regData = await resolveRegistrationData(regIdOrData);
  if (!regData) {
    alert('Could not load team details.');
    return;
  }

  setTextById('dos-team-code', regData.team_code);
  setTextById('dos-team-name', regData.team_name);
  setTextById('dos-track', regData.track);
  setTextById('dos-registered-at', regData.registered_at_ist || '-');
  setTextById('dos-updated-at', regData.updated_at_ist || '-');
  setTextById('dos-project-title', regData.idea_title || regData.project_title || 'N/A');
  setTextById('dos-project-synopsis', regData.idea_summary || regData.project_synopsis || 'No summary provided.');

  const descEl = document.getElementById('dos-idea-description');
  if (descEl) descEl.textContent = regData.idea_description || 'No detailed description provided.';

  const pptFilenameEl = document.getElementById('dos-ppt-filename');
  const pptDownloadLink = document.getElementById('dos-ppt-download');
  const resolvedPptUrl = window.AntrothonAPI.assetUrl(regData.idea_ppt_path);
  if (regData.idea_ppt_filename || resolvedPptUrl) {
    if (pptFilenameEl) pptFilenameEl.textContent = regData.idea_ppt_filename || 'Cloud Presentation';
    if (pptDownloadLink) {
      if (isSafeUrl(resolvedPptUrl)) {
        pptDownloadLink.style.display = 'inline-block';
        pptDownloadLink.href = resolvedPptUrl;
        pptDownloadLink.target = '_blank';
        pptDownloadLink.rel = 'noopener noreferrer';
      } else {
        pptDownloadLink.style.display = 'none';
      }
    }
  } else {
    if (pptFilenameEl) pptFilenameEl.textContent = 'None attached';
    if (pptDownloadLink) pptDownloadLink.style.display = 'none';
  }

  setTextById('dos-leader-name', regData.leader_name);
  setTextById('dos-leader-email', regData.leader_email);
  setTextById('dos-leader-phone', regData.leader_phone);
  setTextById('dos-leader-college', regData.college_name || regData.leader_college);
  const leaderTags = [];
  if (regData.leader_degree) leaderTags.push(regData.leader_degree);
  if (regData.leader_department) leaderTags.push(regData.leader_department);
  let deptText = leaderTags.join(' - ');
  if (regData.leader_year || regData.leader_gender) {
    deptText += ` (${[regData.leader_year, regData.leader_gender].filter(Boolean).join(' • ')})`;
  }
  setTextById('dos-leader-dept', deptText || '-');

  const isFreeReg = (regData.payment_status === 'free' || Number(regData.amount_paid || 0) === 0);
  setTextById('dos-payment-status', isFreeReg ? 'FREE ENTRY (₹0)' : (regData.payment_status || '').toUpperCase());
  setTextById('dos-payment-id', regData.razorpay_payment_id || (isFreeReg ? 'Free (No Payment Required)' : 'N/A'));
  setTextById('dos-order-id', regData.razorpay_order_id || 'N/A');
  setTextById('dos-payment-timestamp', regData.payment_timestamp_ist || '-');

  const screenshotLink = document.getElementById('dos-screenshot-link');
  const screenshotNone = document.getElementById('dos-screenshot-none');
  const resolvedScreenshot = window.AntrothonAPI.assetUrl(regData.payment_screenshot_url);
  if (isSafeUrl(resolvedScreenshot)) {
    if (screenshotLink) {
      screenshotLink.href = resolvedScreenshot;
      screenshotLink.rel = 'noopener noreferrer';
      screenshotLink.style.display = 'inline-block';
    }
    if (screenshotNone) screenshotNone.style.display = 'none';
  } else {
    if (screenshotLink) screenshotLink.style.display = 'none';
    if (screenshotNone) screenshotNone.style.display = 'inline-block';
  }

  const membersTbody = document.getElementById('dos-members-tbody');
  if (membersTbody) {
    membersTbody.innerHTML = '';
    const members = regData.members || [];
    if (members.length === 0) {
      membersTbody.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--term-steel);">No additional members recorded</td></tr>';
    } else {
      members.forEach((m, idx) => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
          <td style="font-weight:600; color:var(--term-cyan); font-family:var(--font-tactical);">Member ${idx + 2}</td>
          <td><strong>${escapeHtml(m.name || '-')}</strong></td>
          <td>${escapeHtml(m.email || '-')}<br><small style="color:var(--term-steel);">${escapeHtml(m.phone || '-')}</small></td>
          <td>${escapeHtml(m.degree || '')}${m.degree && m.department ? ' - ' : ''}${escapeHtml(m.department || '')}<br><small style="color:var(--term-steel);">${escapeHtml(m.year || '')}${m.gender ? ' • ' + escapeHtml(m.gender) : ''}</small></td>
        `;
        membersTbody.appendChild(tr);
      });
    }
  }

  const statusSelect = document.getElementById('dos-status-select');
  if (statusSelect) statusSelect.value = regData.status || 'submitted';

  const saveBtn = document.getElementById('btn-save-dossier-status');
  if (saveBtn) {
    saveBtn.disabled = false;
    saveBtn.textContent = 'Save Status';
    saveBtn.onclick = async () => {
      saveBtn.disabled = true;
      saveBtn.textContent = 'Saving...';
      try {
        const res = await window.AntrothonAPI.fetch(`/api/admin/registration/${regData.id}/status`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ status: statusSelect ? statusSelect.value : 'submitted' })
        });
        if (res.status === 401) return redirectToLogin();
        const data = await res.json();
        if (res.ok && data.success) {
          alert('Status updated successfully.');
          closeDossier();
          await loadAdminDashboard();
        } else {
          alert('Failed to update status.');
          saveBtn.disabled = false;
          saveBtn.textContent = 'Save Status';
        }
      } catch (e) {
        alert('Network error.');
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save Status';
      }
    };
  }

  const deleteBtn = document.getElementById('btn-delete-dossier');
  if (deleteBtn) {
    deleteBtn.onclick = () => deleteRegistration(regData.id, regData.team_name, regData.team_code);
  }

  modal.classList.add('open');
}

async function deleteRegistration(regId, teamName, teamCode) {
  if (!teamName || !teamCode) {
    const regData = await resolveRegistrationData(regId);
    if (regData) {
      teamName = regData.team_name;
      teamCode = regData.team_code;
    }
  }
  teamName = teamName || 'Team';
  teamCode = teamCode || `ID #${regId}`;

  const confirmMsg = `Are you sure you want to delete this registration?\n\nTeam: ${teamName} (${teamCode})\n\nThis will permanently delete the team details and uploaded files. This action cannot be undone.\n\nDo you want to continue?`;
  if (!confirm(confirmMsg)) return;

  try {
    const res = await window.AntrothonAPI.fetch(`/api/admin/registration/${regId}`, {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' }
    });
    if (res.status === 401) return redirectToLogin();
    const data = await res.json();
    if (res.ok && data.success) {
      alert(data.message || 'Team registration deleted successfully.');
      closeDossier();
      await loadAdminDashboard();
    } else {
      alert(data.detail || data.message || 'Failed to delete registration.');
    }
  } catch (err) {
    console.error('Delete error:', err);
    alert('Network error while deleting registration.');
  }
}

function closeDossier() {
  document.getElementById('dossier-modal')?.classList.remove('open');
}

let editMembersList = [];
let currentEditingRegId = null;

async function openEditModal(regIdOrData) {
  const modal = document.getElementById('edit-modal');
  if (!modal) return;

  const regData = await resolveRegistrationData(regIdOrData);
  if (!regData) {
    alert('Could not load team details for editing.');
    return;
  }

  currentEditingRegId = regData.id;

  const setVal = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.value = val !== undefined && val !== null ? val : '';
  };

  setTextById('edit-team-code-title', regData.team_code);
  setVal('edit-team-name', regData.team_name);
  setVal('edit-college-name', regData.college_name || regData.leader_college);
  setVal('edit-track', regData.track);

  setVal('edit-leader-name', regData.leader_name);
  setVal('edit-leader-phone', regData.leader_phone);
  setVal('edit-leader-email', regData.leader_email);
  setVal('edit-leader-degree', regData.leader_degree);
  setVal('edit-leader-year', regData.leader_year || '3rd Year');
  setVal('edit-leader-gender', regData.leader_gender);
  setVal('edit-leader-dept', regData.leader_department);
  setVal('edit-leader-id', regData.leader_id_number);

  setVal('edit-idea-title', regData.idea_title || regData.project_title);
  setVal('edit-idea-summary', regData.idea_summary || regData.project_synopsis);
  setVal('edit-idea-description', regData.idea_description);

  setVal('edit-ppt-filename', regData.idea_ppt_filename);
  const pptPathInput = document.getElementById('edit-ppt-path');
  if (pptPathInput) {
    pptPathInput.value = regData.idea_ppt_path || '';
    const testPptLink = document.getElementById('edit-ppt-test-link');
    const resolvedUrl = window.AntrothonAPI.assetUrl(regData.idea_ppt_path);
    if (testPptLink) {
      if (isSafeUrl(resolvedUrl)) {
        testPptLink.href = resolvedUrl;
        testPptLink.rel = 'noopener noreferrer';
        testPptLink.style.display = 'inline-block';
      } else {
        testPptLink.style.display = 'none';
      }
    }
    pptPathInput.oninput = () => {
      if (testPptLink) {
        const val = window.AntrothonAPI.assetUrl(pptPathInput.value.trim());
        if (isSafeUrl(val)) {
          testPptLink.href = val;
          testPptLink.rel = 'noopener noreferrer';
          testPptLink.style.display = 'inline-block';
        } else {
          testPptLink.style.display = 'none';
        }
      }
    };
  }

  const defaultRegFee = dashboardConfig.registrationFeeInr;
  setVal('edit-status', regData.status || 'submitted');
  setVal('edit-payment-status', regData.payment_status || 'free');
  setVal('edit-amount-paid', (regData.amount_paid !== undefined && regData.amount_paid !== null) ? regData.amount_paid : defaultRegFee);
  setVal('edit-admin-notes', regData.admin_notes);

  editMembersList = Array.isArray(regData.members) ? JSON.parse(JSON.stringify(regData.members)) : [];
  renderEditMembers();

  const saveBtn = document.getElementById('btn-save-edit');
  if (saveBtn) {
    saveBtn.disabled = false;
    saveBtn.textContent = 'Save Changes';
  }

  modal.classList.add('open');
}

function renderEditMembers() {
  const container = document.getElementById('edit-members-container');
  if (!container) return;
  container.innerHTML = '';

  if (editMembersList.length === 0) {
    container.innerHTML = '<p style="color:var(--term-steel); font-size:12px; margin:4px 0;">No additional team members added.</p>';
    return;
  }

  editMembersList.forEach((m, idx) => {
    const card = document.createElement('div');
    card.className = 'hud-panel';
    card.style.cssText = 'padding:12px; margin-bottom:12px; background:rgba(0,0,0,0.35); border-color:var(--term-border); border-radius:3px;';
    card.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <span style="font-family:var(--font-tactical); font-size:11px; color:var(--term-red); font-weight:700;">
          Team Member #${idx + 2} ${idx >= (dashboardConfig.minTeamMembers - 1) ? '(Optional)' : '(Required)'}
        </span>
        <button type="button" onclick="removeEditMember(${idx})" style="background:none; border:none; color:#ff6b6b; cursor:pointer; font-size:11px; font-family:var(--font-tactical);">
          ✕ Remove
        </button>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(160px, 1fr)); gap:10px;">
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Full Name *</label>
          <input type="text" class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" value="${escapeHtml(m.name || '')}" onchange="editMembersList[${idx}].name = this.value">
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Mobile *</label>
          <input type="tel" class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" value="${escapeHtml(m.phone || '')}" onchange="editMembersList[${idx}].phone = this.value">
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Email *</label>
          <input type="email" class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" value="${escapeHtml(m.email || '')}" onchange="editMembersList[${idx}].email = this.value">
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Gender</label>
          <select class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" onchange="editMembersList[${idx}].gender = this.value">
            <option value="">-- Gender --</option>
            <option value="Male" ${m.gender === 'Male' ? 'selected' : ''}>Male</option>
            <option value="Female" ${m.gender === 'Female' ? 'selected' : ''}>Female</option>
            <option value="Other" ${m.gender === 'Other' ? 'selected' : ''}>Other</option>
          </select>
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Degree</label>
          <select class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" onchange="editMembersList[${idx}].degree = this.value">
            <option value="">-- Degree --</option>
            <option value="B.E / B.Tech" ${m.degree === 'B.E / B.Tech' ? 'selected' : ''}>B.E / B.Tech</option>
            <option value="B.Sc" ${m.degree === 'B.Sc' ? 'selected' : ''}>B.Sc</option>
            <option value="BCA" ${m.degree === 'BCA' ? 'selected' : ''}>BCA</option>
            <option value="B.Com" ${m.degree === 'B.Com' ? 'selected' : ''}>B.Com</option>
            <option value="BBA" ${m.degree === 'BBA' ? 'selected' : ''}>BBA</option>
            <option value="B.A" ${m.degree === 'B.A' ? 'selected' : ''}>B.A</option>
            <option value="M.E / M.Tech" ${m.degree === 'M.E / M.Tech' ? 'selected' : ''}>M.E / M.Tech</option>
            <option value="MCA" ${m.degree === 'MCA' ? 'selected' : ''}>MCA</option>
            <option value="M.Sc" ${m.degree === 'M.Sc' ? 'selected' : ''}>M.Sc</option>
            <option value="MBA" ${m.degree === 'MBA' ? 'selected' : ''}>MBA</option>
            <option value="Other" ${m.degree === 'Other' ? 'selected' : ''}>Other</option>
          </select>
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Year</label>
          <select class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" onchange="editMembersList[${idx}].year = this.value">
            <option value="1st Year" ${m.year === '1st Year' ? 'selected' : ''}>1st Year</option>
            <option value="2nd Year" ${m.year === '2nd Year' ? 'selected' : ''}>2nd Year</option>
            <option value="3rd Year" ${m.year === '3rd Year' || !m.year ? 'selected' : ''}>3rd Year</option>
            <option value="4th Year" ${m.year === '4th Year' ? 'selected' : ''}>4th Year</option>
            <option value="PG / Masters" ${m.year === 'PG / Masters' ? 'selected' : ''}>PG / Masters</option>
          </select>
        </div>
        <div>
          <label style="font-size:10px; color:var(--term-steel); display:block; margin-bottom:3px;">Department</label>
          <input type="text" class="form-control" style="font-size:12px; padding:6px 10px; width:100%; box-sizing:border-box;" value="${escapeHtml(m.department || '')}" onchange="editMembersList[${idx}].department = this.value">
        </div>
      </div>
    `;
    container.appendChild(card);
  });
}

function addEditMember() {
  const maxCrew = dashboardConfig.maxTeamMembers - 1;
  const maxTotal = dashboardConfig.maxTeamMembers;
  if (editMembersList.length >= maxCrew) {
    alert(`Maximum ${maxTotal} members allowed (1 Leader + ${maxCrew} Team Members).`);
    return;
  }
  editMembersList.push({
    id: editMembersList.length + 2,
    name: '', phone: '', email: '', gender: '', degree: '', department: '', year: '3rd Year'
  });
  renderEditMembers();
}

function removeEditMember(idx) {
  editMembersList.splice(idx, 1);
  renderEditMembers();
}

async function saveParticipantEdit() {
  if (!currentEditingRegId) return;
  const saveBtn = document.getElementById('btn-save-edit');
  if (saveBtn) {
    saveBtn.disabled = true;
    saveBtn.textContent = 'Saving changes...';
  }

  const getVal = (id, fallback = '') => {
    const el = document.getElementById(id);
    return el ? el.value.trim() : fallback;
  };

  const defaultFee = dashboardConfig.registrationFeeInr;
  const parsedAmount = parseInt(getVal('edit-amount-paid', String(defaultFee)), 10);
  const payload = {
    team_name: getVal('edit-team-name'),
    college_name: getVal('edit-college-name'),
    track: getVal('edit-track'),
    leader_name: getVal('edit-leader-name'),
    leader_phone: getVal('edit-leader-phone'),
    leader_email: getVal('edit-leader-email'),
    leader_degree: getVal('edit-leader-degree'),
    leader_year: getVal('edit-leader-year', '3rd Year'),
    leader_gender: getVal('edit-leader-gender'),
    leader_department: getVal('edit-leader-dept'),
    leader_id_number: getVal('edit-leader-id'),
    idea_title: getVal('edit-idea-title'),
    idea_summary: getVal('edit-idea-summary'),
    idea_description: getVal('edit-idea-description'),
    idea_ppt_filename: getVal('edit-ppt-filename'),
    idea_ppt_path: getVal('edit-ppt-path'),
    status: getVal('edit-status', 'submitted'),
    payment_status: getVal('edit-payment-status', 'free'),
    amount_paid: Number.isNaN(parsedAmount) ? defaultFee : parsedAmount,
    admin_notes: getVal('edit-admin-notes'),
    members: editMembersList
  };

  try {
    const res = await window.AntrothonAPI.fetch(`/api/admin/registration/${currentEditingRegId}/edit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (res.status === 401) return redirectToLogin();
    const data = await res.json();
    if (res.ok && data.success) {
      alert('Team details saved successfully!');
      closeEditModal();
      await loadAdminDashboard();
    } else {
      alert(data.message || 'Failed to save changes.');
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save Changes';
      }
    }
  } catch (err) {
    console.error('Save error:', err);
    alert('Network error while saving changes.');
    if (saveBtn) {
      saveBtn.disabled = false;
      saveBtn.textContent = 'Save Changes';
    }
  }
}

function closeEditModal() {
  document.getElementById('edit-modal')?.classList.remove('open');
}

document.addEventListener('click', (e) => {
  if (e.target && e.target.classList && e.target.classList.contains('modal-backdrop')) {
    e.target.classList.remove('open');
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-backdrop.open').forEach(m => m.classList.remove('open'));
  }
});

async function openAuditHistoryModal() {
  const modal = document.getElementById('audit-modal');
  if (!modal) return;
  modal.classList.add('open');

  const tbody = document.getElementById('audit-logs-tbody');
  if (tbody) {
    tbody.innerHTML = '<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--term-steel); font-family:var(--font-tactical);">Loading edit history...</td></tr>';
  }

  try {
    const res = await window.AntrothonAPI.fetch('/api/admin/audit-logs');
    if (res.status === 401) return redirectToLogin();
    const data = await res.json();
    if (res.ok && data.success) {
      renderAuditLogs(data.logs || []);
    } else {
      if (tbody) tbody.innerHTML = '<tr><td colspan="6" style="text-align:center; padding:20px; color:var(--term-red);">Failed to load edit history.</td></tr>';
    }
  } catch (err) {
    if (tbody) tbody.innerHTML = '<tr><td colspan="6" style="text-align:center; padding:20px; color:var(--term-red);">Network error loading edit history.</td></tr>';
  }
}

function renderAuditLogs(logs) {
  const tbody = document.getElementById('audit-logs-tbody');
  if (!tbody) return;
  tbody.innerHTML = '';

  if (logs.length === 0) {
    tbody.innerHTML = '<tr><td colspan="6" style="text-align:center; padding:32px; color:var(--term-steel);">No edit history recorded yet.<br><small style="margin-top:6px; display:block;">Edits made from the admin panel will appear here.</small></td></tr>';
    return;
  }

  logs.forEach(log => {
    const tr = document.createElement('tr');
    tr.style.borderBottom = '1px solid rgba(255,255,255,0.06)';

    const changesObj = log.changes || {};
    const changeKeys = Object.keys(changesObj);
    let diffHtml = '';
    if (changeKeys.length === 0) {
      diffHtml = `<span style="color:var(--term-steel); font-size:11px;">${escapeHtml(log.summary || 'No detailed diff.')}</span>`;
    } else {
      diffHtml = '<div style="display:flex; flex-direction:column; gap:6px; max-width:360px; font-size:11px;">';
      changeKeys.forEach(k => {
        const item = changesObj[k];
        const oldVal = item ? (typeof item.old === 'object' ? JSON.stringify(item.old) : String(item.old || '(empty)')) : '';
        const newVal = item ? (typeof item.new === 'object' ? JSON.stringify(item.new) : String(item.new || '(empty)')) : '';
        const fieldName = k.replace(/_/g, ' ').toUpperCase();
        diffHtml += `
          <div>
            <strong style="color:var(--term-cyan); font-family:var(--font-tactical); font-size:10px;">${fieldName}:</strong><br>
            <span style="color:#ff6b6b; text-decoration:line-through; word-break:break-all;">${escapeHtml(oldVal.substring(0, 50))}${oldVal.length > 50 ? '...' : ''}</span>
            &rarr;
            <span style="color:#00e676; font-weight:600; word-break:break-all;">${escapeHtml(newVal.substring(0, 50))}${newVal.length > 50 ? '...' : ''}</span>
          </div>
        `;
      });
      diffHtml += '</div>';
    }

    const actionBadge = log.action === 'undo'
      ? '<span class="status-badge" style="background:rgba(0,210,255,0.15); color:var(--term-cyan); border:1px solid var(--term-cyan); font-size:10px;">UNDONE</span>'
      : '<span class="status-badge" style="background:rgba(255,208,0,0.15); color:var(--term-red); border:1px solid var(--term-red); font-size:10px;">EDITED</span>';

    const undoButtonHtml = log.is_undone
      ? '<span style="color:var(--term-steel); font-size:11px; font-family:var(--font-tactical);">[Already Undone]</span>'
      : log.action === 'undo'
      ? '<span style="color:var(--term-steel); font-size:11px;">-</span>'
      : `<button type="button" class="btn-cyber-outline" style="padding:4px 10px; font-size:11px; color:#ff9f0a; border-color:rgba(255,159,10,0.4);" data-team-name="${escapeHtml(log.team_name || '')}" onclick="undoAuditLog(${Number(log.id)}, this)">&#8630; Undo</button>`;

    const sourceTag = (log.changed_by && String(log.changed_by).toLowerCase().includes('google sheets'))
      ? `<div style="margin-top:4px;"><span style="font-size:10px; color:#00e676; font-family:var(--font-tactical);">via ${escapeHtml(log.changed_by)}</span></div>`
      : '';

    tr.innerHTML = `
      <td>#${Number(log.id)}</td>
      <td style="white-space:nowrap; font-family:var(--font-tactical); font-size:11px; color:var(--term-steel);">${escapeHtml(log.created_at_ist)}</td>
      <td><strong style="color:#fff;">${escapeHtml(log.team_name)}</strong><br><code style="color:var(--term-red); font-size:11px;">${escapeHtml(log.team_code)}</code></td>
      <td>${actionBadge}${sourceTag}</td>
      <td>${diffHtml}</td>
      <td style="text-align:center;">${undoButtonHtml}</td>
    `;
    tbody.appendChild(tr);
  });
}

async function undoAuditLog(logId, btnOrName) {
  const teamName = (btnOrName && btnOrName.dataset) ? (btnOrName.dataset.teamName || '') : (btnOrName || '');
  const confirmMsg = `Are you sure you want to undo this edit for Team "${teamName}"?\n\nThis will restore all changed fields back to how they were before this edit.\n\nDo you want to continue?`;
  if (!confirm(confirmMsg)) return;

  try {
    const res = await window.AntrothonAPI.fetch(`/api/admin/audit-log/${logId}/undo`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    });
    if (res.status === 401) return redirectToLogin();
    const data = await res.json();
    if (res.ok && data.success) {
      alert(data.message || 'Edit undone successfully!');
      closeAuditModal();
      await loadAdminDashboard();
    } else {
      alert(data.message || 'Failed to undo edit.');
    }
  } catch (err) {
    console.error('Undo error:', err);
    alert('Network error while undoing edit.');
  }
}

function closeAuditModal() {
  document.getElementById('audit-modal')?.classList.remove('open');
}

async function downloadExportFile(endpoint, fallbackFilename) {
  try {
    const res = await window.AntrothonAPI.fetch(endpoint);
    if (res.status === 401) return redirectToLogin();
    if (!res.ok) {
      alert(`Export failed (HTTP ${res.status}).`);
      return;
    }
    const disposition = res.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : fallbackFilename;
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 3000);
  } catch (err) {
    alert('Network error during export.');
  }
}

async function handleAdminLogout() {
  try {
    await window.AntrothonAPI.fetch('/api/admin/logout', { method: 'POST' });
  } catch (e) {}
  redirectToLogin();
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('btn-close-dossier')?.addEventListener('click', closeDossier);
  document.getElementById('btn-export-excel')?.addEventListener('click', () => {
    downloadExportFile('/api/admin/export/excel', 'ANTROTHON_27_Registrations.xlsx');
  });
  document.getElementById('btn-export-csv')?.addEventListener('click', () => {
    downloadExportFile('/api/admin/export/csv', 'ANTROTHON_27_Registrations.csv');
  });
  document.getElementById('btn-admin-logout')?.addEventListener('click', handleAdminLogout);

  const dateRangeSelect = document.querySelector('select[name="date_range"]');
  const regDateInput = document.querySelector('input[name="reg_date"]');
  if (dateRangeSelect && regDateInput) {
    dateRangeSelect.addEventListener('change', () => {
      if (dateRangeSelect.value) regDateInput.value = '';
    });
    regDateInput.addEventListener('change', () => {
      if (regDateInput.value) dateRangeSelect.value = '';
    });
  }

  loadAdminDashboard();
});
