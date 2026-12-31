/**
 * ANTROTHON'27 - REGISTRATION WIZARD & CHUNKED UPLOAD CLIENT (Cloudflare Pages -> Render)
 */

let currentStep = 1;
const totalSteps = 3;

let MIN_TEAM_MEMBERS = 3;
let MAX_TEAM_MEMBERS = 4;
let REG_FEE_INR = 0;
let IS_FREE_REGISTRATION = true;

let membersList = [];
function initDefaultMembersList() {
  membersList = [];
  for (let i = 2; i <= MIN_TEAM_MEMBERS; i++) {
    membersList.push({
      id: i,
      name: '',
      phone: '',
      email: '',
      gender: '',
      degree: '',
      department: '',
      year: ''
    });
  }
}
initDefaultMembersList();

let selectedPptFile = null;
let selectedScreenshotFile = null;
let uploadedFilesCache = {
  ppt: null,
  screenshot: null
};

function applyRuntimeConfigToRegisterUI(cfg) {
  if (!cfg) return;

  window.APP_CONFIG = {
    minTeamMembers: cfg.min_team_members || 3,
    maxTeamMembers: cfg.max_team_members || 4,
    registrationFeeInr: typeof cfg.registration_fee_inr === 'number' ? cfg.registration_fee_inr : 0,
    finalistFeePerHeadInr: typeof cfg.finalist_fee_per_head_inr === 'number' ? cfg.finalist_fee_per_head_inr : 350,
    paymentMode: cfg.payment_mode || 'free',
    isFreeRegistration: !!cfg.is_free_registration,
    upiId: cfg.upi_id || '',
    upiPayeeName: cfg.upi_payee_name || '',
    upiQrImage: cfg.upi_qr_image || '/static/img/payment_qr.jpg',
    bankAccountName: cfg.bank_account_name || '',
    bankAccountNumber: cfg.bank_account_number || '',
    bankName: cfg.bank_name || '',
    bankBranch: cfg.bank_branch || '',
    bankIfsc: cfg.bank_ifsc || ''
  };

  MIN_TEAM_MEMBERS = window.APP_CONFIG.minTeamMembers;
  MAX_TEAM_MEMBERS = window.APP_CONFIG.maxTeamMembers;
  REG_FEE_INR = window.APP_CONFIG.registrationFeeInr;
  IS_FREE_REGISTRATION = !!(
    window.APP_CONFIG.isFreeRegistration || REG_FEE_INR <= 0 || window.APP_CONFIG.paymentMode === 'free'
  );

  // Sync member count labels if bounds changed
  while (1 + membersList.length < MIN_TEAM_MEMBERS) {
    membersList.push({
      id: membersList.length + 2,
      name: '', phone: '', email: '', gender: '', degree: '', department: '', year: ''
    });
  }
  renderMembersContainer();

  const teamManifestTitle = document.getElementById('crew-manifest-title');
  if (teamManifestTitle) {
    teamManifestTitle.textContent = `CREW MEMBERS // UNIT MANIFEST (MIN ${MIN_TEAM_MEMBERS}, MAX ${MAX_TEAM_MEMBERS} TOTAL)`;
  }

  const finalistNote = document.getElementById('free-finalist-fee-note');
  if (finalistNote) {
    finalistNote.textContent = `(The ₹${window.APP_CONFIG.finalistFeePerHeadInr}/participant finalist fee applies only if your team is shortlisted on 20 Jan 2027.)`;
  }

  // Toggle Free vs Paid Step 3 UI
  const freeSummaryRow = document.getElementById('summary-row-free');
  const paidSummaryRow = document.getElementById('summary-row-paid');
  const freeBanner = document.getElementById('free-entry-banner');
  const paidPanel = document.getElementById('paid-entry-panel');
  const verifyFree = document.getElementById('verify-text-free');
  const verifyPaid = document.getElementById('verify-text-paid');

  if (freeSummaryRow) freeSummaryRow.style.display = IS_FREE_REGISTRATION ? 'flex' : 'none';
  if (paidSummaryRow) paidSummaryRow.style.display = IS_FREE_REGISTRATION ? 'none' : 'flex';
  if (freeBanner) freeBanner.style.display = IS_FREE_REGISTRATION ? 'block' : 'none';
  if (paidPanel) paidPanel.style.display = IS_FREE_REGISTRATION ? 'none' : 'block';
  if (verifyFree) verifyFree.style.display = IS_FREE_REGISTRATION ? 'inline' : 'none';
  if (verifyPaid) verifyPaid.style.display = IS_FREE_REGISTRATION ? 'none' : 'inline';

  if (!IS_FREE_REGISTRATION) {
    const isBank = window.APP_CONFIG.paymentMode === 'bank_transfer';
    const paidFeeTitle = document.getElementById('paid-fee-heading');
    if (paidFeeTitle) paidFeeTitle.textContent = `// OFFICIAL REGISTRATION FEE PAYMENT (₹${REG_FEE_INR})`;
    const paidModeBadge = document.getElementById('paid-mode-badge');
    if (paidModeBadge) paidModeBadge.textContent = isBank ? 'NEFT / IMPS / UPI BANK TRANSFER' : 'SCAN & PAY VIA ANY UPI APP';
    const gridEl = document.getElementById('paid-payment-grid');
    if (gridEl) gridEl.className = isBank ? 'bank-payment-grid' : 'upi-payment-grid';

    const bankCard = document.getElementById('bank-payment-card');
    const upiCard = document.getElementById('upi-qr-card');
    if (bankCard) bankCard.style.display = isBank ? 'block' : 'none';
    if (upiCard) upiCard.style.display = isBank ? 'none' : 'block';

    const setEl = (id, text) => {
      const el = document.getElementById(id);
      if (el) el.textContent = text;
    };
    setEl('bank-acc-name', window.APP_CONFIG.bankAccountName);
    setEl('bank-acc-no', window.APP_CONFIG.bankAccountNumber);
    setEl('bank-name-val', window.APP_CONFIG.bankName);
    setEl('bank-branch-val', window.APP_CONFIG.bankBranch);
    setEl('bank-ifsc-code', window.APP_CONFIG.bankIfsc);
    setEl('bank-payable-fee', `₹${REG_FEE_INR}`);

    const qrImg = document.getElementById('upi-qr-img');
    if (qrImg) qrImg.src = window.APP_CONFIG.upiQrImage || '/static/img/payment_qr.jpg';
    setEl('upi-payee-name', window.APP_CONFIG.upiPayeeName);
    setEl('upi-id-badge', window.APP_CONFIG.upiId);
    const deepLink = document.getElementById('upi-app-deep-link');
    if (deepLink) {
      deepLink.href = `upi://pay?pa=${encodeURIComponent(window.APP_CONFIG.upiId)}&pn=${encodeURIComponent(window.APP_CONFIG.upiPayeeName)}&am=${REG_FEE_INR}&cu=INR`;
    }
    const utrLabel = document.getElementById('upi-utr-label');
    if (utrLabel) {
      utrLabel.innerHTML = (isBank ? 'Transaction Reference ID / UTR Number' : '12-Digit UPI Transaction ID / UTR Number') + ' <span class="required">*</span>';
    }
  }
}

function renderMembersContainer() {
  const container = document.getElementById('members-container');
  if (!container) return;

  container.innerHTML = '';

  membersList.forEach((m, idx) => {
    const memberNum = idx + 2;
    const isOptional = memberNum > MIN_TEAM_MEMBERS;
    const card = document.createElement('div');
    card.className = 'member-card';
    card.id = `member-card-${memberNum}`;

    card.innerHTML = `
      <div class="member-card-header">
        <span class="member-badge-title">CREW MEMBER #${memberNum} ${isOptional ? '(4TH MEMBER — ALL FIELDS REQUIRED)' : '(REQUIRED UNIT)'}</span>
        ${membersList.length > (MIN_TEAM_MEMBERS - 1) ? `
          <button type="button" class="btn-remove-member" onclick="removeMember(${idx})">
            ✕ REMOVE
          </button>
        ` : ''}
      </div>
      <div class="form-grid">
        <div class="form-group">
          <label class="form-label">Member Full Name <span class="required">*</span></label>
          <input type="text" class="form-control" data-idx="${idx}" data-field="name" value="${escapeHtml(m.name || '')}" placeholder="Full Name" required>
          <span class="form-hint">Crew member #${memberNum} full name.</span>
        </div>
        <div class="form-group">
          <label class="form-label">Member Mobile Number <span class="required">*</span></label>
          <input type="tel" class="form-control" data-idx="${idx}" data-field="phone" value="${escapeHtml(m.phone || '')}" placeholder="10-digit mobile" required>
          <span class="form-hint">10-digit primary mobile number.</span>
        </div>
        <div class="form-group">
          <label class="form-label">Member Email ID <span class="required">*</span></label>
          <input type="email" class="form-control" data-idx="${idx}" data-field="email" value="${escapeHtml(m.email || '')}" placeholder="Email Address" required>
          <span class="form-hint">Official email address.</span>
        </div>
        <div class="form-group">
          <label class="form-label">Gender <span class="required">*</span></label>
          <select class="form-control" data-idx="${idx}" data-field="gender" required>
            <option value="">-- Select Gender --</option>
            <option value="Male" ${m.gender === 'Male' ? 'selected' : ''}>Male</option>
            <option value="Female" ${m.gender === 'Female' ? 'selected' : ''}>Female</option>
            <option value="Other" ${m.gender === 'Other' ? 'selected' : ''}>Other</option>
          </select>
          <span class="form-hint">Gender identity.</span>
        </div>
        <div class="form-group">
          <label class="form-label">Degree <span class="required">*</span></label>
          <select class="form-control" data-idx="${idx}" data-field="degree" required>
            <option value="">-- Select Degree --</option>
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
          <span class="form-hint">Degree program enrolled in.</span>
        </div>
        <div class="form-group">
          <label class="form-label">Year of Study <span class="required">*</span></label>
          <select class="form-control" data-idx="${idx}" data-field="year" required>
            <option value="">-- Select Year of Study --</option>
            <option value="1st Year" ${m.year === '1st Year' ? 'selected' : ''}>1st Year</option>
            <option value="2nd Year" ${m.year === '2nd Year' ? 'selected' : ''}>2nd Year</option>
            <option value="3rd Year" ${m.year === '3rd Year' ? 'selected' : ''}>3rd Year</option>
            <option value="4th Year" ${m.year === '4th Year' ? 'selected' : ''}>4th Year</option>
          </select>
          <span class="form-hint">Current academic year of study.</span>
        </div>
        <div class="form-group" style="grid-column: 1 / -1;">
          <label class="form-label">Department / Branch <span class="required">*</span></label>
          <input type="text" class="form-control" data-idx="${idx}" data-field="department" value="${escapeHtml(m.department || '')}" placeholder="e.g. Computer Science" required>
          <span class="form-hint">Academic department &amp; branch of study.</span>
        </div>
      </div>
    `;
    container.appendChild(card);
  });

  container.querySelectorAll('input, select').forEach(input => {
    const updateHandler = (e) => {
      const idx = parseInt(e.target.dataset.idx, 10);
      const field = e.target.dataset.field;
      if (membersList[idx] && field) {
        membersList[idx][field] = e.target.value.trim();
      }
    };
    input.addEventListener('input', updateHandler);
    input.addEventListener('change', updateHandler);
  });

  const totalCrew = 1 + membersList.length;
  const countEl = document.getElementById('total-crew-count');
  if (countEl) countEl.textContent = `${totalCrew} / ${MAX_TEAM_MEMBERS} UNITS`;

  const dynamicCountEl = document.getElementById('members-dynamic-count');
  if (dynamicCountEl) dynamicCountEl.textContent = membersList.length;

  const totalUnitsEl = document.getElementById('total-units-badge');
  if (totalUnitsEl) totalUnitsEl.textContent = `${totalCrew} Units`;

  const addBtn = document.getElementById('btn-add-member');
  if (addBtn) {
    if (membersList.length >= (MAX_TEAM_MEMBERS - 1)) {
      addBtn.disabled = true;
      addBtn.textContent = `MAX TEAM CAPACITY REACHED (${MAX_TEAM_MEMBERS})`;
    } else {
      addBtn.disabled = false;
      addBtn.textContent = `+ ADD TEAM MEMBER (UP TO ${MAX_TEAM_MEMBERS})`;
    }
  }
}

function escapeHtml(text) {
  if (!text) return '';
  return text
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function addMember() {
  if (membersList.length >= (MAX_TEAM_MEMBERS - 1)) {
    alert(`Maximum team size is ${MAX_TEAM_MEMBERS} members (1 Leader + ${MAX_TEAM_MEMBERS - 1} Crew Members).`);
    return;
  }
  membersList.push({
    id: membersList.length + 2,
    name: '', phone: '', email: '', gender: '', degree: '', department: '', year: ''
  });
  renderMembersContainer();
  if (window.cyberAudio) window.cyberAudio.playTargetLock();
}

function removeMember(idx) {
  if (membersList.length <= (MIN_TEAM_MEMBERS - 1)) {
    alert(`Minimum team size is ${MIN_TEAM_MEMBERS} members (1 Leader + ${MIN_TEAM_MEMBERS - 1} Members).`);
    return;
  }
  membersList.splice(idx, 1);
  renderMembersContainer();
}

let teamNameAvailability = {
  checkedName: '',
  isChecking: false,
  isAvailable: false,
  message: ''
};
let teamNameDebounceTimer = null;

async function verifyTeamName(name, silent = false) {
  const cleanName = (name || '').trim();
  const badgeEl = document.getElementById('team-name-badge');
  const iconEl = document.getElementById('team-name-icon');
  const feedbackEl = document.getElementById('team-name-feedback');
  const defaultHintEl = document.getElementById('team-name-default-hint');
  const inputEl = document.getElementById('team_name');

  if (!cleanName) {
    teamNameAvailability = { checkedName: '', isChecking: false, isAvailable: false, message: '' };
    if (badgeEl) badgeEl.style.display = 'none';
    if (iconEl) iconEl.style.display = 'none';
    if (feedbackEl) feedbackEl.style.display = 'none';
    if (defaultHintEl) defaultHintEl.style.display = 'block';
    if (inputEl) {
      inputEl.style.borderColor = '';
      inputEl.style.boxShadow = '';
    }
    return false;
  }

  if (teamNameAvailability.checkedName.toLowerCase() === cleanName.toLowerCase() && !teamNameAvailability.isChecking) {
    return teamNameAvailability.isAvailable;
  }

  teamNameAvailability.isChecking = true;
  if (!silent) {
    if (badgeEl) {
      badgeEl.style.display = 'inline-block';
      badgeEl.style.color = 'var(--term-amber)';
      badgeEl.textContent = '[CHECKING TEAM NAME...]';
    }
    if (iconEl) {
      iconEl.style.display = 'block';
      iconEl.style.color = 'var(--term-amber)';
      iconEl.innerHTML = '&#9881;';
    }
  }

  try {
    const res = await window.AntrothonAPI.fetch(`/api/check-team-name?name=${encodeURIComponent(cleanName)}`);
    const data = await res.json();
    teamNameAvailability.checkedName = cleanName;
    teamNameAvailability.isChecking = false;
    teamNameAvailability.isAvailable = !!data.available;
    teamNameAvailability.message = data.message || '';

    if (defaultHintEl) defaultHintEl.style.display = 'none';
    if (feedbackEl) feedbackEl.style.display = 'block';
    if (badgeEl) badgeEl.style.display = 'inline-block';
    if (iconEl) iconEl.style.display = 'block';

    if (data.available) {
      if (badgeEl) {
        badgeEl.style.color = '#00ff66';
        badgeEl.textContent = '[TEAM NAME AVAILABLE]';
      }
      if (iconEl) {
        iconEl.style.color = '#00ff66';
        iconEl.innerHTML = '&#10004;';
      }
      if (feedbackEl) {
        feedbackEl.style.color = '#00ff66';
        feedbackEl.innerHTML = `&#10004; Team name <strong>${escapeHtml(cleanName)}</strong> is available.`;
      }
      if (inputEl) {
        inputEl.style.borderColor = '#00ff66';
        inputEl.style.boxShadow = '0 0 10px rgba(0, 255, 102, 0.2)';
      }
      return true;
    } else {
      if (badgeEl) {
        badgeEl.style.color = 'var(--term-red)';
        badgeEl.textContent = '[TEAM NAME TAKEN]';
      }
      if (iconEl) {
        iconEl.style.color = 'var(--term-red)';
        iconEl.innerHTML = '&#10006;';
      }
      if (feedbackEl) {
        feedbackEl.style.color = 'var(--term-red)';
        feedbackEl.innerHTML = `&#10006; <strong>${escapeHtml(cleanName)}</strong> is already taken by another team (team names are unique & case-insensitive). Please choose a different team name.`;
      }
      if (inputEl) {
        inputEl.style.borderColor = 'var(--term-red)';
        inputEl.style.boxShadow = '0 0 10px rgba(255, 208, 0, 0.3)';
      }
      return false;
    }
  } catch (err) {
    console.error('Error verifying team name:', err);
    teamNameAvailability.isChecking = false;
    return true;
  }
}

function setupTeamNameValidator() {
  const teamNameInput = document.getElementById('team_name');
  if (!teamNameInput) return;

  teamNameInput.addEventListener('input', (e) => {
    clearTimeout(teamNameDebounceTimer);
    const val = e.target.value.trim();
    if (!val) {
      verifyTeamName('');
      return;
    }
    teamNameDebounceTimer = setTimeout(() => {
      verifyTeamName(val);
    }, 350);
  });

  teamNameInput.addEventListener('blur', (e) => {
    clearTimeout(teamNameDebounceTimer);
    const val = e.target.value.trim();
    if (val) {
      verifyTeamName(val);
    }
  });
}

function setActiveStepUI(step) {
  currentStep = step;
  document.querySelectorAll('.form-step').forEach(el => el.classList.remove('active'));
  document.getElementById(`form-step-${step}`)?.classList.add('active');

  const progressPercent = ((step - 1) / (totalSteps - 1)) * 100;
  const progressBar = document.getElementById('wizard-progress-bar');
  if (progressBar) progressBar.style.width = `${progressPercent}%`;

  document.querySelectorAll('.step-node').forEach((node, idx) => {
    const nodeStep = idx + 1;
    node.classList.remove('active', 'completed');
    if (nodeStep === step) {
      node.classList.add('active');
    } else if (nodeStep < step) {
      node.classList.add('completed');
    }
  });
}

function focusFieldOnStep(stepNum, elOrSelector) {
  if (currentStep !== stepNum) {
    setActiveStepUI(stepNum);
  }
  const el = typeof elOrSelector === 'string' ? document.querySelector(elOrSelector) : elOrSelector;
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    try { el.focus(); } catch (e) {}
  }
}

function isValidEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test((email || '').trim());
}

function isValidPhone(phone) {
  const digits = (phone || '').replace(/\D/g, '');
  return digits.length >= 10 && digits.length <= 15;
}

async function goToStep(step) {
  if (step > currentStep) {
    for (let s = currentStep; s < step; s++) {
      if (s !== currentStep) {
        setActiveStepUI(s);
      }
      const isValid = await validateCurrentStep(s);
      if (!isValid) return;
    }
  }

  setActiveStepUI(step);
  if (step === 3) {
    populateReviewSummary();
  }
  window.scrollTo({ top: 140, behavior: 'smooth' });
}

function isDirectPaymentMode() {
  const mode = window.APP_CONFIG && window.APP_CONFIG.paymentMode;
  return mode === 'upi_qr' || mode === 'bank_transfer';
}

function validateDirectPaymentInputs(onResetButton) {
  if (IS_FREE_REGISTRATION) {
    return { valid: true, utr: '', screenshot: null };
  }

  const upiInput = document.getElementById('upi_transaction_id');
  const upiVal = upiInput ? upiInput.value.trim() : '';
  const screenshotInput = document.getElementById('payment_screenshot');
  const screenshotToUpload = selectedScreenshotFile || (screenshotInput && screenshotInput.files ? screenshotInput.files[0] : null);

  if (isDirectPaymentMode()) {
    const isBank = window.APP_CONFIG && window.APP_CONFIG.paymentMode === 'bank_transfer';
    if (!upiVal || upiVal.length < 6 || !/[A-Za-z0-9]/.test(upiVal)) {
      alert(isBank
        ? 'Transaction Reference ID / UTR Number is compulsory (minimum 6 characters) after completing the bank transfer.'
        : '12-Digit UPI Transaction ID / UTR Number is compulsory (minimum 6 characters) after completing payment.');
      if (onResetButton) onResetButton();
      focusFieldOnStep(3, upiInput);
      return { valid: false, utr: upiVal, screenshot: screenshotToUpload };
    }
    if (!screenshotToUpload || screenshotToUpload.size === 0) {
      alert(isBank
        ? 'Payment Screenshot / Receipt upload is compulsory to verify your bank transfer.'
        : 'Payment Screenshot upload (GPay / PhonePe / Paytm receipt) is compulsory to verify your registration.');
      if (onResetButton) onResetButton();
      focusFieldOnStep(3, '#screenshot-drop-zone');
      return { valid: false, utr: upiVal, screenshot: screenshotToUpload };
    }
  }

  return { valid: true, utr: upiVal, screenshot: screenshotToUpload };
}

async function validateCurrentStep(step) {
  if (step === 1) {
    const membersContainer = document.getElementById('members-container');
    if (membersContainer) {
      membersContainer.querySelectorAll('[data-idx][data-field]').forEach(el => {
        const idx = parseInt(el.dataset.idx, 10);
        const field = el.dataset.field;
        if (membersList[idx] && field) {
          membersList[idx][field] = (el.value || '').trim();
        }
      });
    }
    const teamNameInput = document.getElementById('team_name');
    const teamName = teamNameInput?.value.trim();
    const collegeName = document.getElementById('college_name')?.value.trim();
    const track = document.getElementById('track')?.value;
    const leaderName = document.getElementById('leader_name')?.value.trim();
    const leaderPhone = document.getElementById('leader_phone')?.value.trim();
    const leaderEmail = document.getElementById('leader_email')?.value.trim();

    if (!teamName) {
      alert('Please enter your Team Name.');
      focusFieldOnStep(1, teamNameInput);
      return false;
    }

    const isAvailable = await verifyTeamName(teamName);
    if (!isAvailable) {
      alert(`Team name "${teamName}" is already taken by another team.\n\nTeam names must be strictly unique (case-insensitive) so that any miscommunication will not occur. Please enter a different team name.`);
      focusFieldOnStep(1, teamNameInput);
      return false;
    }

    if (!collegeName) {
      alert('Please enter your College / Institution Name.');
      focusFieldOnStep(1, '#college_name');
      return false;
    }
    if (!track) {
      alert('Please select an Operational Hackathon Track.');
      focusFieldOnStep(1, '#track');
      return false;
    }
    if (!leaderName) {
      alert('Please enter the Team Leader Name.');
      focusFieldOnStep(1, '#leader_name');
      return false;
    }
    if (!isValidPhone(leaderPhone)) {
      alert('Please provide a valid 10-digit Mobile Number for the Team Leader.');
      focusFieldOnStep(1, '#leader_phone');
      return false;
    }
    if (!isValidEmail(leaderEmail)) {
      alert('Please provide a valid Email Address for the Team Leader.');
      focusFieldOnStep(1, '#leader_email');
      return false;
    }

    const leaderDegree = document.getElementById('leader_degree')?.value;
    const leaderDepartment = document.getElementById('leader_department')?.value.trim();
    const leaderYear = document.getElementById('leader_year')?.value;
    const leaderGender = document.getElementById('leader_gender')?.value;

    if (!leaderGender) {
      alert('Please select Gender for the Team Leader.');
      focusFieldOnStep(1, '#leader_gender');
      return false;
    }
    if (!leaderDegree) {
      alert('Please select Degree for the Team Leader.');
      focusFieldOnStep(1, '#leader_degree');
      return false;
    }
    if (!leaderYear) {
      alert('Please select Year of Study for the Team Leader.');
      focusFieldOnStep(1, '#leader_year');
      return false;
    }
    if (!leaderDepartment) {
      alert('Please enter Department / Branch for the Team Leader.');
      focusFieldOnStep(1, '#leader_department');
      return false;
    }

    const totalUnits = 1 + membersList.length;
    if (totalUnits < MIN_TEAM_MEMBERS || totalUnits > MAX_TEAM_MEMBERS) {
      alert(`Team size must be between ${MIN_TEAM_MEMBERS} and ${MAX_TEAM_MEMBERS} members.`);
      focusFieldOnStep(1, '#members-container');
      return false;
    }

    for (let i = 0; i < membersList.length; i++) {
      const m = membersList[i];
      const memberNum = i + 2;
      if (!(m.name || '').trim()) {
        alert(`Please enter the Full Name for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="name"]`);
        return false;
      }
      if (!isValidPhone(m.phone)) {
        alert(`Please enter a valid 10-digit Mobile Number for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="phone"]`);
        return false;
      }
      if (!isValidEmail(m.email)) {
        alert(`Please enter a valid Email ID for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="email"]`);
        return false;
      }
      if (!(m.gender || '').trim()) {
        alert(`Please select Gender for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="gender"]`);
        return false;
      }
      if (!(m.degree || '').trim()) {
        alert(`Please select Degree for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="degree"]`);
        return false;
      }
      if (!(m.year || '').trim()) {
        alert(`Please select Year of Study for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="year"]`);
        return false;
      }
      if (!(m.department || '').trim()) {
        alert(`Please enter Department / Branch for Crew Member #${memberNum}.`);
        focusFieldOnStep(1, `#member-card-${memberNum} [data-field="department"]`);
        return false;
      }
    }
  } else if (step === 2) {
    const ideaTitle = document.getElementById('idea_title')?.value.trim();
    const ideaSummary = document.getElementById('idea_summary')?.value.trim();
    const ideaDesc = document.getElementById('idea_description')?.value.trim();

    if (!ideaTitle) {
      alert('Please provide an Idea Title.');
      focusFieldOnStep(2, '#idea_title');
      return false;
    }
    if (ideaTitle.length > 100) {
      alert(`Idea Title exceeds 100 characters limit (Current: ${ideaTitle.length}). Please shorten it.`);
      focusFieldOnStep(2, '#idea_title');
      return false;
    }

    if (!ideaSummary) {
      alert('Please provide an Abstract / Summary of your proposal.');
      focusFieldOnStep(2, '#idea_summary');
      return false;
    }
    if (ideaSummary.length > 10000) {
      alert(`Abstract exceeds 10,000 characters limit (Current: ${ideaSummary.length}).`);
      focusFieldOnStep(2, '#idea_summary');
      return false;
    }

    if (!ideaDesc) {
      alert('Please provide an Idea Description.');
      focusFieldOnStep(2, '#idea_description');
      return false;
    }
    if (ideaDesc.length > 50000) {
      alert(`Idea Description exceeds 50,000 characters limit (Current: ${ideaDesc.length}).`);
      focusFieldOnStep(2, '#idea_description');
      return false;
    }

    const pptInput = document.getElementById('idea_ppt');
    const pptFile = selectedPptFile || (pptInput && pptInput.files ? pptInput.files[0] : null);
    if (!pptFile || pptFile.size === 0) {
      alert('Please upload your Idea Presentation file (.pptx, .ppt, or .pdf).');
      focusFieldOnStep(2, '#file-drop-zone');
      return false;
    }
  } else if (step === 3) {
    const paymentCheck = validateDirectPaymentInputs();
    if (!paymentCheck.valid) {
      return false;
    }
  }
  return true;
}

function formatBytes(bytes, decimals = 2) {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
}

function handleFileSelection(file) {
  const errorEl = document.getElementById('file-error-msg');
  const labelEl = document.getElementById('file-upload-label');
  const infoEl = document.getElementById('file-upload-info');
  const dropZone = document.getElementById('file-drop-zone');
  const fileInput = document.getElementById('idea_ppt');

  if (!file) return;

  const resetFileUI = () => {
    dropZone?.classList.remove('has-file');
    selectedPptFile = null;
    uploadedFilesCache.ppt = null;
    if (fileInput) fileInput.value = '';
    if (labelEl) labelEl.textContent = 'Click to Browse or Drag & Drop Presentation File';
    if (infoEl) infoEl.innerHTML = 'Formats: <strong>.pptx, .ppt, .pdf</strong> &bull; Size: <strong>Up to 10MB</strong> &bull; Direct Google Drive Storage';
    const sumPptEl = document.getElementById('sum-ppt-file');
    if (sumPptEl) sumPptEl.textContent = 'None attached';
  };

  const validExtensions = ['.ppt', '.pptx', '.pdf'];
  const ext = '.' + file.name.split('.').pop().toLowerCase();

  if (!validExtensions.includes(ext)) {
    if (errorEl) {
      errorEl.textContent = 'Invalid file format. Please upload a .pptx, .ppt, or .pdf presentation.';
      errorEl.style.display = 'block';
    }
    resetFileUI();
    return;
  }

  if (file.size === 0) {
    if (errorEl) {
      errorEl.textContent = 'Uploaded presentation file is empty. Please choose a valid file.';
      errorEl.style.display = 'block';
    }
    resetFileUI();
    return;
  }

  const maxBytes = 10 * 1024 * 1024;
  if (file.size > maxBytes) {
    if (errorEl) {
      errorEl.textContent = `File size (${formatBytes(file.size)}) exceeds the maximum allowed limit of 10MB.`;
      errorEl.style.display = 'block';
    }
    resetFileUI();
    return;
  }

  if (errorEl) errorEl.style.display = 'none';
  selectedPptFile = file;
  uploadedFilesCache.ppt = null;

  if (labelEl) labelEl.textContent = `Attached: ${file.name}`;
  if (infoEl) infoEl.textContent = `Size: ${formatBytes(file.size)} • Ready for upload`;
  dropZone?.classList.add('has-file');

  if (typeof cyberAudio !== 'undefined') cyberAudio.playTargetLock();
}

function setupCharacterCounters() {
  const counters = [
    { inputId: 'idea_title', counterId: 'char-count-title', max: 100 },
    { inputId: 'idea_summary', counterId: 'char-count-summary', max: 10000 },
    { inputId: 'idea_description', counterId: 'char-count-desc', max: 50000 }
  ];

  counters.forEach(({ inputId, counterId, max }) => {
    const input = document.getElementById(inputId);
    const counter = document.getElementById(counterId);
    if (!input || !counter) return;

    const updateCount = () => {
      const len = input.value.length;
      counter.textContent = `${len.toLocaleString()} / ${max.toLocaleString()} characters`;
      counter.classList.remove('limit-near', 'limit-reached');
      if (len >= max) {
        counter.classList.add('limit-reached');
      } else if (len >= max * 0.9) {
        counter.classList.add('limit-near');
      }
    };

    input.addEventListener('input', updateCount);
    updateCount();
  });
}

function setupFileUpload() {
  const dropZone = document.getElementById('file-drop-zone');
  const fileInput = document.getElementById('idea_ppt');
  if (!dropZone || !fileInput) return;

  dropZone.addEventListener('click', (e) => {
    if (e.target !== fileInput) fileInput.click();
  });

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) handleFileSelection(e.target.files[0]);
  });

  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('drag-over');
  });

  dropZone.addEventListener('dragleave', (e) => {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
  });

  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      try { fileInput.files = e.dataTransfer.files; } catch (err) {}
      handleFileSelection(e.dataTransfer.files[0]);
    }
  });

  if (fileInput.files && fileInput.files[0]) {
    handleFileSelection(fileInput.files[0]);
  }

  setupScreenshotUpload();
}

function handleScreenshotSelection(file) {
  const errorEl = document.getElementById('screenshot-error-msg');
  const labelEl = document.getElementById('screenshot-upload-label');
  const infoEl = document.getElementById('screenshot-upload-info');
  const dropZone = document.getElementById('screenshot-drop-zone');
  const fileInput = document.getElementById('payment_screenshot');
  const sumScreenEl = document.getElementById('sum-screenshot-file');

  if (!file) return;

  const resetScreenshotUI = () => {
    dropZone?.classList.remove('has-file');
    if (dropZone) dropZone.style.borderColor = 'var(--term-green)';
    selectedScreenshotFile = null;
    uploadedFilesCache.screenshot = null;
    if (fileInput) fileInput.value = '';
    if (labelEl) labelEl.textContent = 'Click to Browse or Drag & Drop Screenshot';
    if (infoEl) infoEl.innerHTML = 'PNG, JPG, WEBP, or PDF &bull; Saved directly to Google Drive for jury review';
    if (sumScreenEl) {
      sumScreenEl.textContent = 'Required — Upload Below';
      sumScreenEl.style.color = 'var(--term-amber)';
    }
  };

  const validExtensions = ['.png', '.jpg', '.jpeg', '.webp', '.pdf'];
  const ext = '.' + file.name.split('.').pop().toLowerCase();

  if (!validExtensions.includes(ext)) {
    if (errorEl) {
      errorEl.textContent = 'Invalid format. Please upload an image (.png, .jpg, .webp) or .pdf screenshot.';
      errorEl.style.display = 'block';
    }
    resetScreenshotUI();
    return;
  }

  if (file.size === 0) {
    if (errorEl) {
      errorEl.textContent = 'Uploaded screenshot file is empty. Please choose a valid image or PDF receipt.';
      errorEl.style.display = 'block';
    }
    resetScreenshotUI();
    return;
  }

  const maxBytes = 10 * 1024 * 1024;
  if (file.size > maxBytes) {
    if (errorEl) {
      errorEl.textContent = `File size (${formatBytes(file.size)}) exceeds the maximum allowed limit of 10MB.`;
      errorEl.style.display = 'block';
    }
    resetScreenshotUI();
    return;
  }

  if (errorEl) errorEl.style.display = 'none';
  selectedScreenshotFile = file;
  uploadedFilesCache.screenshot = null;

  if (labelEl) labelEl.textContent = `Attached: ${file.name}`;
  if (infoEl) infoEl.textContent = `Size: ${formatBytes(file.size)} • Ready to upload to Google Drive`;
  dropZone?.classList.add('has-file');
  if (dropZone) dropZone.style.borderColor = '#00e676';

  if (sumScreenEl) {
    sumScreenEl.textContent = `${file.name} (${formatBytes(file.size)})`;
    sumScreenEl.style.color = 'var(--term-green)';
  }

  if (typeof cyberAudio !== 'undefined') cyberAudio.playTargetLock();
}

function setupScreenshotUpload() {
  const dropZone = document.getElementById('screenshot-drop-zone');
  const fileInput = document.getElementById('payment_screenshot');
  if (!dropZone || !fileInput) return;

  dropZone.addEventListener('click', (e) => {
    if (e.target !== fileInput) fileInput.click();
  });

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) handleScreenshotSelection(e.target.files[0]);
  });

  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('drag-over');
  });

  dropZone.addEventListener('dragleave', (e) => {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
  });

  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('drag-over');
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      try { fileInput.files = e.dataTransfer.files; } catch (err) {}
      handleScreenshotSelection(e.dataTransfer.files[0]);
    }
  });

  if (fileInput.files && fileInput.files[0]) {
    handleScreenshotSelection(fileInput.files[0]);
  }
}

function populateReviewSummary() {
  document.getElementById('sum-team-name').textContent = document.getElementById('team_name')?.value || '-';
  document.getElementById('sum-college').textContent = document.getElementById('college_name')?.value || '-';
  document.getElementById('sum-track').textContent = document.getElementById('track')?.value || '-';

  const leaderName = document.getElementById('leader_name')?.value || '-';
  const leaderPhone = document.getElementById('leader_phone')?.value || '';
  const leaderEmail = document.getElementById('leader_email')?.value || '';
  const leaderDegree = document.getElementById('leader_degree')?.value || '';
  const leaderYear = document.getElementById('leader_year')?.value || '';
  const leaderDept = document.getElementById('leader_department')?.value || '';
  const leaderGender = document.getElementById('leader_gender')?.value || '';

  let leaderDetails = leaderName;
  const tagParts = [];
  if (leaderDegree) tagParts.push(leaderDegree);
  if (leaderYear) tagParts.push(leaderYear);
  if (leaderDept) tagParts.push(leaderDept);
  if (leaderGender) tagParts.push(leaderGender);
  if (tagParts.length > 0) leaderDetails += ` [${tagParts.join(' • ')}]`;
  if (leaderPhone || leaderEmail) leaderDetails += ` (${[leaderPhone, leaderEmail].filter(Boolean).join(' | ')})`;
  document.getElementById('sum-leader').textContent = leaderDetails;

  document.getElementById('sum-crew-size').textContent = `${1 + membersList.length} Units (Leader + ${membersList.length} Crew)`;
  document.getElementById('sum-idea-title').textContent = document.getElementById('idea_title')?.value || '-';

  const pptInputEl = document.getElementById('idea_ppt');
  const effectivePpt = selectedPptFile || (pptInputEl && pptInputEl.files ? pptInputEl.files[0] : null);
  const pptEl = document.getElementById('sum-ppt-file');
  if (effectivePpt) {
    pptEl.textContent = `${effectivePpt.name} (${formatBytes(effectivePpt.size)})`;
  } else {
    pptEl.textContent = 'None attached';
  }

  const screenInputEl = document.getElementById('payment_screenshot');
  const effectiveScreen = selectedScreenshotFile || (screenInputEl && screenInputEl.files ? screenInputEl.files[0] : null);
  const screenEl = document.getElementById('sum-screenshot-file');
  if (screenEl) {
    if (effectiveScreen) {
      screenEl.textContent = `${effectiveScreen.name} (${formatBytes(effectiveScreen.size)})`;
      screenEl.style.color = 'var(--term-green)';
    } else {
      screenEl.textContent = 'Required — Upload Below';
      screenEl.style.color = 'var(--term-amber)';
    }
  }
}

const DIRECT_UPLOAD_MAX_BYTES = Math.floor(2.5 * 1024 * 1024);
const CHUNK_UPLOAD_BYTES = Math.floor(1.8 * 1024 * 1024);

async function parseApiResponse(res, fallbackMsg) {
  try {
    const rawText = await res.text();
    return JSON.parse(rawText);
  } catch (err) {
    if (res.status === 413) {
      return {
        success: false,
        message: 'Upload size exceeded server limit (HTTP 413). Please ensure your presentation file is under 10MB and try again.'
      };
    }
    if (res.status === 504 || res.status === 502) {
      return {
        success: false,
        message: `Backend server is waking up or timed out (HTTP ${res.status}). Please wait a moment and click submit again.`
      };
    }
    return {
      success: false,
      message: `${fallbackMsg} (HTTP ${res.status}). Please try again.`
    };
  }
}

function generateUploadId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().replace(/-/g, '');
  }
  return 'up_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10);
}

async function compressImageIfNeeded(file, maxBytesTarget = 1200 * 1024) {
  if (!file || !file.type || !file.type.startsWith('image/') || file.size <= maxBytesTarget) {
    return file;
  }
  const imgUrl = URL.createObjectURL(file);
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = imgUrl;
    });
    const maxDim = 1800;
    let width = img.naturalWidth || img.width;
    let height = img.naturalHeight || img.height;
    if (width > maxDim || height > maxDim) {
      const scale = Math.min(maxDim / width, maxDim / height);
      width = Math.round(width * scale);
      height = Math.round(height * scale);
    }
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.drawImage(img, 0, 0, width, height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
      if (blob && blob.size > 0 && blob.size < file.size) {
        const baseName = file.name.replace(/\.[^.]+$/, '');
        return new File([blob], `${baseName}.jpg`, { type: 'image/jpeg', lastModified: file.lastModified });
      }
    }
  } catch (err) {
    console.warn('Screenshot compression skipped:', err);
  } finally {
    URL.revokeObjectURL(imgUrl);
  }
  return file;
}

async function uploadFileWithChunkFallback(file, fileKind, teamName, onProgressText) {
  const fileKey = `${fileKind}:${file.name}:${file.size}:${file.lastModified || 0}`;
  const cached = uploadedFilesCache[fileKind];
  if (cached && cached.key === fileKey && cached.token) {
    return cached.token;
  }

  const labelWord = fileKind === 'screenshot' ? 'PAYMENT RECEIPT' : 'PRESENTATION';
  const fileToSend = fileKind === 'screenshot' ? await compressImageIfNeeded(file) : file;

  if (fileToSend.size <= DIRECT_UPLOAD_MAX_BYTES) {
    if (onProgressText) onProgressText(`UPLOADING ${labelWord}...`);
    const fd = new FormData();
    fd.append('file', fileToSend);
    fd.append('file_kind', fileKind);
    fd.append('team_name', teamName);

    const res = await window.AntrothonAPI.fetch('/api/upload-file', { method: 'POST', body: fd });
    const data = await parseApiResponse(res, `${labelWord} upload failed`);
    if (!res.ok || !data.success || !data.upload_token) {
      throw new Error(data.message || `${labelWord} upload failed. Please try again.`);
    }
    uploadedFilesCache[fileKind] = { key: fileKey, token: data.upload_token };
    return data.upload_token;
  }

  const uploadId = generateUploadId();
  const totalChunks = Math.ceil(fileToSend.size / CHUNK_UPLOAD_BYTES);

  for (let idx = 0; idx < totalChunks; idx++) {
    if (onProgressText) onProgressText(`UPLOADING ${labelWord} (${idx + 1}/${totalChunks})...`);
    const start = idx * CHUNK_UPLOAD_BYTES;
    const end = Math.min(start + CHUNK_UPLOAD_BYTES, fileToSend.size);
    const chunkBlob = fileToSend.slice(start, end);

    const cfd = new FormData();
    cfd.append('upload_id', uploadId);
    cfd.append('chunk_index', String(idx));
    cfd.append('total_chunks', String(totalChunks));
    cfd.append('file_kind', fileKind);
    cfd.append('filename', fileToSend.name);
    cfd.append('chunk', chunkBlob, fileToSend.name);

    const chunkRes = await window.AntrothonAPI.fetch('/api/upload-file/chunk', { method: 'POST', body: cfd });
    const chunkData = await parseApiResponse(chunkRes, `Failed to upload ${labelWord} part ${idx + 1}`);
    if (!chunkRes.ok || !chunkData.success) {
      throw new Error(chunkData.message || `Failed uploading ${labelWord} chunk ${idx + 1}.`);
    }
  }

  if (onProgressText) onProgressText(`SAVING ${labelWord} TO GOOGLE DRIVE...`);
  const completeRes = await window.AntrothonAPI.fetch('/api/upload-file/complete', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      upload_id: uploadId,
      total_chunks: totalChunks,
      file_kind: fileKind,
      filename: fileToSend.name,
      team_name: teamName
    })
  });
  const completeData = await parseApiResponse(completeRes, `Failed to finalize ${labelWord}`);
  if (!completeRes.ok || !completeData.success || !completeData.upload_token) {
    throw new Error(completeData.message || `Could not save ${labelWord} to Google Drive. Please try again.`);
  }

  uploadedFilesCache[fileKind] = { key: fileKey, token: completeData.upload_token };
  return completeData.upload_token;
}

async function initiateRegistrationAndPayment() {
  const payBtn = document.getElementById('btn-proceed-pay');
  const origBtnHtml = payBtn.innerHTML;
  const resetSubmitBtn = () => {
    payBtn.disabled = false;
    payBtn.innerHTML = origBtnHtml;
  };

  if (!(await validateCurrentStep(1))) return;
  if (!(await validateCurrentStep(2))) return;

  const paymentCheck = validateDirectPaymentInputs(resetSubmitBtn);
  if (!paymentCheck.valid) return;

  const teamName = document.getElementById('team_name').value.trim();
  const fileInput = document.getElementById('idea_ppt');
  const fileToUpload = selectedPptFile || (fileInput && fileInput.files ? fileInput.files[0] : null);

  payBtn.disabled = true;
  payBtn.textContent = 'PREPARING REGISTRATION...';

  let pptUploadToken = '';
  let screenshotUploadToken = '';

  try {
    if (fileToUpload) {
      pptUploadToken = await uploadFileWithChunkFallback(
        fileToUpload,
        'ppt',
        teamName,
        (statusMsg) => { payBtn.textContent = statusMsg; }
      );
    }

    if (!IS_FREE_REGISTRATION && paymentCheck.screenshot) {
      screenshotUploadToken = await uploadFileWithChunkFallback(
        paymentCheck.screenshot,
        'screenshot',
        teamName,
        (statusMsg) => { payBtn.textContent = statusMsg; }
      );
    }
  } catch (uploadErr) {
    console.error('Upload error:', uploadErr);
    alert(uploadErr.message || 'File upload failed. Please check your connection and try again.');
    resetSubmitBtn();
    return;
  }

  payBtn.textContent = 'TRANSMITTING REGISTRATION...';

  const formData = new FormData();
  formData.append('team_name', teamName);
  formData.append('college_name', document.getElementById('college_name').value.trim());
  formData.append('track', document.getElementById('track').value);

  formData.append('leader_name', document.getElementById('leader_name').value.trim());
  formData.append('leader_phone', document.getElementById('leader_phone').value.trim());
  formData.append('leader_email', document.getElementById('leader_email').value.trim());
  formData.append('leader_college', document.getElementById('college_name').value.trim());
  formData.append('leader_degree', document.getElementById('leader_degree')?.value || '');
  formData.append('leader_department', document.getElementById('leader_department')?.value.trim() || '');
  formData.append('leader_year', document.getElementById('leader_year')?.value || '');
  formData.append('leader_gender', document.getElementById('leader_gender')?.value || '');

  formData.append('idea_title', document.getElementById('idea_title').value.trim());
  formData.append('idea_summary', document.getElementById('idea_summary').value.trim());
  formData.append('idea_description', document.getElementById('idea_description').value.trim());

  formData.append('members', JSON.stringify(membersList));
  formData.append('preview_mode', 'false');

  if (paymentCheck.utr) formData.append('upi_transaction_id', paymentCheck.utr);
  if (pptUploadToken) formData.append('ppt_upload_token', pptUploadToken);
  if (screenshotUploadToken) formData.append('screenshot_upload_token', screenshotUploadToken);

  try {
    const res = await window.AntrothonAPI.fetch('/api/register', {
      method: 'POST',
      body: formData
    });

    const data = await parseApiResponse(res, 'Server error');
    if (!res.ok || !data.success) {
      alert(data.message || 'Registration failed. Please check form data.');
      resetSubmitBtn();
      if (data.message && data.message.toLowerCase().includes('team name')) {
        setActiveStepUI(1);
        const nameInput = document.getElementById('team_name');
        if (nameInput) {
          nameInput.focus();
          verifyTeamName(nameInput.value);
        }
      }
      return;
    }

    if (data.redirect_url || data.team_code) {
      const targetUrl = data.team_code
        ? `/confirmation?code=${encodeURIComponent(data.team_code)}`
        : data.redirect_url;
      window.location.href = targetUrl;
      return;
    }

    const order = data.order;
    const teamCode = data.team_code;

    function launchRazorpayCheckout() {
      const options = {
        key: order.key_id,
        amount: order.amount,
        currency: order.currency || 'INR',
        name: "ANTROTHON'27",
        description: order.description || `Team Registration Fee (₹${REG_FEE_INR})`,
        order_id: order.order_id,
        handler: async function (response) {
          verifyPaymentOnServer({
            team_code: teamCode,
            razorpay_order_id: response.razorpay_order_id,
            razorpay_payment_id: response.razorpay_payment_id,
            razorpay_signature: response.razorpay_signature
          });
        },
        prefill: {
          name: document.getElementById('leader_name').value.trim(),
          email: document.getElementById('leader_email').value.trim(),
          contact: document.getElementById('leader_phone').value.trim()
        },
        theme: { color: '#ffd000' },
        modal: { ondismiss: function () { resetSubmitBtn(); } }
      };
      const rzp = new Razorpay(options);
      rzp.on('payment.failed', function (response) {
        alert('Payment Failed: ' + (response.error.description || 'Transaction declined.'));
        resetSubmitBtn();
      });
      rzp.open();
    }

    if (typeof Razorpay !== 'undefined') {
      launchRazorpayCheckout();
    } else {
      payBtn.textContent = 'CONNECTING TO SECURE GATEWAY...';
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.onload = () => launchRazorpayCheckout();
      script.onerror = () => {
        alert('Could not load secure Razorpay gateway. Please check your internet connection or disable ad-blockers and try again.');
        resetSubmitBtn();
      };
      document.head.appendChild(script);
    }
  } catch (err) {
    console.error(err);
    alert('Network error connecting to registration server.');
    resetSubmitBtn();
  }
}

async function verifyPaymentOnServer(payload) {
  try {
    const res = await window.AntrothonAPI.fetch('/api/payment/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const result = await res.json();
    if (res.ok && result.success) {
      window.location.href = `/confirmation?code=${encodeURIComponent(payload.team_code)}`;
    } else {
      alert(result.message || 'Payment verification failed.');
    }
  } catch (e) {
    alert('Error verifying payment.');
  }
}

document.addEventListener('DOMContentLoaded', async () => {
  renderMembersContainer();
  setupCharacterCounters();
  setupFileUpload();
  setupTeamNameValidator();

  const addBtn = document.getElementById('btn-add-member');
  if (addBtn) addBtn.addEventListener('click', addMember);

  const payBtn = document.getElementById('btn-proceed-pay');
  if (payBtn) payBtn.addEventListener('click', initiateRegistrationAndPayment);

  if (window.AntrothonAPI) {
    const cfg = await window.AntrothonAPI.loadPublicConfig();
    if (cfg) {
      applyRuntimeConfigToRegisterUI(cfg);
      if (window.updateCountdownTarget && cfg.registration_deadline) {
        window.updateCountdownTarget(cfg.registration_deadline);
      }
    }
  }
});
