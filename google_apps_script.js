/**
 * ANTROTHON'27 — GOOGLE APPS SCRIPT v4.0 (DRIVE + TWO-WAY GOOGLE SHEETS SYNC)
 *
 * Maintains two clean sheets automatically:
 * 1. "Registrations"     (All teams — 14 clean columns)
 * 2. "Shortlisted Teams" (Shortlisted finalists only)
 *
 * Supports real-time Two-Way Sync:
 * - Registrations / Website Admin edits -> Automatically pushes to Google Sheets
 * - Edits inside Google Sheets         -> Automatically pushes to Website DB & sibling tab
 *
 * SETUP STEPS:
 * 1. Replace all code in Code.gs with this entire file and click Save.
 * 2. Run "testPermissions" once and approve permissions (Drive, Sheets, Triggers, External Requests).
 * 3. Deploy -> Manage deployments -> Edit (pencil) -> Version: "New version" -> Deploy.
 */

var DEFAULT_SHEET_ID = "1NwrV7-gNTupaM60GNs8wuI7CYPk2yin_6iRHdHz_fHw";
var DEFAULT_TAB_NAME = "Registrations";
var DEFAULT_SHORTLISTED_TAB_NAME = "Shortlisted Teams";
var DEFAULT_BACKEND_WEBHOOK_URL = "https://antrothon-backend.onrender.com/api/sheets/webhook";

var VALID_TRACK_OPTIONS = [
  "Track 1: Human Safety, Rights & Empowerment",
  "Track 2: Health, Education & Digital Innovation",
  "Track 3: Sustainability & Smart Communities"
];

var VALID_STATUS_OPTIONS = [
  "Submitted",
  "Under Review",
  "Shortlisted Finalist",
  "Waitlist",
  "Rejected"
];

var CLEAN_COL_WIDTHS = [
  58,   // 1. S.No
  160,  // 2. Team Code
  175,  // 3. Team Name
  220,  // 4. College Name
  290,  // 5. Team Leader Details
  310,  // 6. Members Details
  88,   // 7. Team Size
  235,  // 8. Track
  165,  // 9. Application Status
  175,  // 10. Transaction ID
  250,  // 11. Transaction Screenshot
  220,  // 12. Idea Title
  250,  // 13. Idea PPT
  205   // 14. Registration Date & Time
];

function jsonResponse(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function extractSheetId(rawId) {
  var s = String(rawId || "").trim();
  if (!s) return "";
  var match = s.match(/\/spreadsheets\/d\/([a-zA-Z0-9-_]+)/);
  return match ? match[1] : s;
}

function saveBridgeConfig(data) {
  if (!data) return;
  try {
    var props = PropertiesService.getScriptProperties();
    var updates = {};
    var sid = extractSheetId(data.sheetId);
    if (sid) updates.SHEET_ID = sid;
    if (data.tabName) updates.TAB_NAME = String(data.tabName).trim();
    if (data.shortlistedTabName) updates.SHORTLISTED_TAB_NAME = String(data.shortlistedTabName).trim();
    if (data.syncWebhookUrl) updates.SYNC_WEBHOOK_URL = String(data.syncWebhookUrl).trim();
    if (data.syncSecret) updates.SYNC_SECRET = String(data.syncSecret).trim();
    if (Object.keys(updates).length > 0) {
      props.setProperties(updates, false);
    }
  } catch (err) {
    Logger.log("saveBridgeConfig note: " + err);
  }
}

function getBridgeConfig(overrideData) {
  var props = PropertiesService.getScriptProperties();
  var sheetId = extractSheetId((overrideData && overrideData.sheetId) || props.getProperty("SHEET_ID") || DEFAULT_SHEET_ID);
  var tabName = String((overrideData && overrideData.tabName) || props.getProperty("TAB_NAME") || DEFAULT_TAB_NAME).trim() || DEFAULT_TAB_NAME;
  var shortlistedTabName = String((overrideData && overrideData.shortlistedTabName) || props.getProperty("SHORTLISTED_TAB_NAME") || DEFAULT_SHORTLISTED_TAB_NAME).trim() || DEFAULT_SHORTLISTED_TAB_NAME;
  var syncWebhookUrl = String((overrideData && overrideData.syncWebhookUrl) || props.getProperty("SYNC_WEBHOOK_URL") || DEFAULT_BACKEND_WEBHOOK_URL).trim();
  var syncSecret = String((overrideData && overrideData.syncSecret) || props.getProperty("SYNC_SECRET") || "").trim();

  return {
    sheetId: sheetId,
    tabName: tabName,
    shortlistedTabName: shortlistedTabName,
    syncWebhookUrl: syncWebhookUrl,
    syncSecret: syncSecret
  };
}

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return jsonResponse({ success: false, error: "Empty or invalid POST body received." });
    }

    var data = JSON.parse(e.postData.contents);
    var action = data.action || "upload_file";

    if (action === "upsert_registration") {
      saveBridgeConfig(data);
      return handleUpsertRegistration(data);
    }
    if (action === "delete_registration") {
      saveBridgeConfig(data);
      return handleDeleteRegistration(data);
    }
    if (action === "sync_all_registrations") {
      saveBridgeConfig(data);
      return handleSyncAllRegistrations(data);
    }

    // Default action: Google Drive file upload (PPTs & Payment Screenshots)
    return handleDriveUpload(data);
  } catch (err) {
    return jsonResponse({
      success: false,
      error: err.toString()
    });
  }
}

function handleDriveUpload(data) {
  var filename = data.filename || ("ANTROTHON_Upload_" + new Date().getTime() + ".pptx");
  var mimeType = data.mimeType || "application/vnd.openxmlformats-officedocument.presentationml.presentation";
  var base64Data = data.base64;
  var folderId = data.folderId;

  if (!base64Data) {
    return jsonResponse({ success: false, error: "No base64 file data provided." });
  }

  var decoded = Utilities.base64Decode(base64Data);
  var blob = Utilities.newBlob(decoded, mimeType, filename);

  var folder = null;
  if (folderId) {
    try {
      folder = DriveApp.getFolderById(folderId);
    } catch (fErr) {
      folder = DriveApp.getRootFolder();
    }
  } else {
    folder = DriveApp.getRootFolder();
  }

  var file = folder.createFile(blob);

  try {
    file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
  } catch (shareErr) {
    // Non-fatal if organizational policy restricts public sharing
  }

  return jsonResponse({
    success: true,
    id: file.getId(),
    url: file.getUrl(),
    filename: file.getName(),
    size: file.getSize(),
    folderId: folder.getId(),
    folderName: folder.getName(),
    version: "4.0"
  });
}

function openSpreadsheetByConfig(rawSheetId) {
  var cfg = getBridgeConfig({ sheetId: rawSheetId });
  var ss = cfg.sheetId ? SpreadsheetApp.openById(cfg.sheetId) : SpreadsheetApp.getActiveSpreadsheet();
  if (!ss) {
    throw new Error("Target Google Sheet not found. Provide GOOGLE_SHEET_ID or bind script to a Google Sheet.");
  }
  return { ss: ss, cfg: cfg };
}

function getOrCreateTab(ss, tabName, reuseEmptyDefaultSheet) {
  var sheet = ss.getSheetByName(tabName);
  if (!sheet) {
    if (reuseEmptyDefaultSheet) {
      var existingSheets = ss.getSheets();
      if (existingSheets.length === 1 && existingSheets[0].getLastRow() === 0 && existingSheets[0].getLastColumn() === 0) {
        sheet = existingSheets[0];
        sheet.setName(tabName);
        return sheet;
      }
    }
    sheet = ss.insertSheet(tabName);
  }
  return sheet;
}

function ensureSheetHeadersAndCleanup(sheet, headers) {
  if (!headers || !headers.length) return;
  var targetCols = headers.length;
  var maxCols = sheet.getMaxColumns();
  var lastCol = sheet.getLastColumn();
  var lastRow = sheet.getLastRow();

  var headerChanged = lastRow === 0 || lastCol !== targetCols;
  if (!headerChanged && lastCol >= targetCols) {
    var currentRow1 = sheet.getRange(1, 1, 1, targetCols).getValues()[0];
    for (var i = 0; i < targetCols; i++) {
      if (String(currentRow1[i] || "").trim() !== String(headers[i] || "").trim()) {
        headerChanged = true;
        break;
      }
    }
  }

  if (headerChanged) {
    if (lastCol > targetCols) {
      sheet.getRange(1, targetCols + 1, Math.max(lastRow, 1), lastCol - targetCols).clearContent();
    }
    if (maxCols > targetCols && maxCols - targetCols <= 60) {
      try {
        sheet.deleteColumns(targetCols + 1, maxCols - targetCols);
      } catch (colErr) { }
    }

    var headerRange = sheet.getRange(1, 1, 1, targetCols);
    headerRange.setValues([headers]);
    headerRange.setFontWeight("bold");
    headerRange.setBackground("#0b0e14");
    headerRange.setFontColor("#ffd000");
    headerRange.setHorizontalAlignment("center");
    headerRange.setVerticalAlignment("middle");
    sheet.setFrozenRows(1);
    sheet.setRowHeight(1, 30);

    for (var c = 0; c < targetCols && c < CLEAN_COL_WIDTHS.length; c++) {
      sheet.setColumnWidth(c + 1, CLEAN_COL_WIDTHS[c]);
    }
  }
}

function applyTabValidations(sheet, headersLength, rowCount) {
  var totalRowsToValidate = Math.max(rowCount + 25, 30);
  try {
    var trackRule = SpreadsheetApp.newDataValidation()
      .requireValueInList(VALID_TRACK_OPTIONS, true)
      .setAllowInvalid(true)
      .build();
    sheet.getRange(2, 8, totalRowsToValidate, 1).setDataValidation(trackRule);

    var statusRule = SpreadsheetApp.newDataValidation()
      .requireValueInList(VALID_STATUS_OPTIONS, true)
      .setAllowInvalid(true)
      .build();
    sheet.getRange(2, 9, totalRowsToValidate, 1).setDataValidation(statusRule);
  } catch (valErr) { }

  if (rowCount > 0 && headersLength >= 14) {
    var dataRange = sheet.getRange(2, 1, rowCount, headersLength);
    dataRange.setVerticalAlignment("top");
    dataRange.setWrap(true);
    sheet.getRange(2, 1, rowCount, 1).setHorizontalAlignment("center");
    sheet.getRange(2, 7, rowCount, 1).setHorizontalAlignment("center");
    sheet.getRange(2, 9, rowCount, 1).setHorizontalAlignment("center");
  }
}

function sanitizeRow(row) {
  return (row || []).map(function (val) {
    if (val === null || val === undefined) return "";
    if (typeof val === "number" || typeof val === "boolean") return val;
    var s = String(val);
    if (s.length > 49000) {
      s = s.substring(0, 49000) + "...";
    }
    if (s.length > 0 && (s[0] === "=" || s[0] === "+" || s[0] === "@" || s[0] === "\t" || s[0] === "\r" || (s[0] === "-" && s.length > 1))) {
      return "'" + s;
    }
    return s;
  });
}

function writeFullTabData(ss, tabName, headers, rows, reuseEmptyDefault) {
  var sheet = getOrCreateTab(ss, tabName, reuseEmptyDefault);
  ensureSheetHeadersAndCleanup(sheet, headers);

  var targetCols = headers.length;
  var prevLastRow = sheet.getLastRow();
  var prevLastCol = Math.max(sheet.getLastColumn(), targetCols);
  if (prevLastRow >= 2) {
    sheet.getRange(2, 1, prevLastRow - 1, prevLastCol).clearContent();
  }

  var sanitizedRows = (rows || []).map(function (r, idx) {
    var clean = sanitizeRow(r);
    clean[0] = idx + 1; // Always enforce sequential S.No
    return clean;
  });

  if (sanitizedRows.length > 0) {
    var writeRange = sheet.getRange(2, 1, sanitizedRows.length, sanitizedRows[0].length);
    writeRange.setValues(sanitizedRows);
  }

  applyTabValidations(sheet, targetCols, sanitizedRows.length);
  return sanitizedRows.length;
}

function renumberSerialColumn(sheet) {
  var lastRow = sheet.getLastRow();
  if (lastRow < 2) return;
  var numbers = [];
  for (var i = 0; i < lastRow - 1; i++) {
    numbers.push([i + 1]);
  }
  sheet.getRange(2, 1, numbers.length, 1).setValues(numbers).setHorizontalAlignment("center");
}

function findRowByTeamCode(sheet, teamCode) {
  var lastRow = sheet.getLastRow();
  if (lastRow < 2) return -1;
  var colB = sheet.getRange(2, 2, lastRow - 1, 1).getValues();
  for (var i = 0; i < colB.length; i++) {
    if (String(colB[i][0] || "").trim() === teamCode) {
      return i + 2;
    }
  }
  return -1;
}

function upsertRowInSheet(sheet, headers, teamCode, row) {
  ensureSheetHeadersAndCleanup(sheet, headers);
  var clean = sanitizeRow(row);
  var matchedRow = findRowByTeamCode(sheet, teamCode);
  var targetRow = matchedRow !== -1 ? matchedRow : (Math.max(sheet.getLastRow(), 1) + 1);
  clean[0] = targetRow - 1;
  sheet.getRange(targetRow, 1, 1, clean.length).setValues([clean]);
  renumberSerialColumn(sheet);
  applyTabValidations(sheet, headers.length, Math.max(sheet.getLastRow() - 1, 0));
  return { row: targetRow, action: matchedRow !== -1 ? "updated" : "inserted" };
}

function deleteRowFromSheet(sheet, teamCode) {
  var lastRow = sheet.getLastRow();
  var deletedCount = 0;
  if (lastRow >= 2) {
    var colB = sheet.getRange(2, 2, lastRow - 1, 1).getValues();
    for (var i = colB.length - 1; i >= 0; i--) {
      if (String(colB[i][0] || "").trim() === teamCode) {
        sheet.deleteRow(i + 2);
        deletedCount++;
      }
    }
    if (deletedCount > 0) {
      renumberSerialColumn(sheet);
    }
  }
  return deletedCount;
}

function handleUpsertRegistration(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var opened = openSpreadsheetByConfig(data.sheetId);
    var ss = opened.ss;
    var cfg = opened.cfg;
    var headers = data.headers || [];
    var row = data.row || [];
    var teamCode = String(data.teamCode || (row.length > 1 ? row[1] : "")).trim();

    if (!teamCode || !row.length) {
      return jsonResponse({ success: false, error: "teamCode and row are required." });
    }

    var regSheet = getOrCreateTab(ss, cfg.tabName, true);
    var resInfo = upsertRowInSheet(regSheet, headers, teamCode, row);

    var shortSheet = getOrCreateTab(ss, cfg.shortlistedTabName, false);
    ensureSheetHeadersAndCleanup(shortSheet, headers);
    if (data.isShortlisted) {
      upsertRowInSheet(shortSheet, headers, teamCode, row);
    } else {
      deleteRowFromSheet(shortSheet, teamCode);
    }

    return jsonResponse({
      success: true,
      action: resInfo.action,
      row: resInfo.row,
      teamCode: teamCode,
      sheetUrl: ss.getUrl(),
      message: "Team " + teamCode + " synced to Google Sheets."
    });
  } finally {
    lock.releaseLock();
  }
}

function handleDeleteRegistration(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var opened = openSpreadsheetByConfig(data.sheetId);
    var ss = opened.ss;
    var cfg = opened.cfg;
    var teamCode = String(data.teamCode || "").trim();
    if (!teamCode) {
      return jsonResponse({ success: false, error: "teamCode is required." });
    }

    var regSheet = ss.getSheetByName(cfg.tabName);
    var delMain = regSheet ? deleteRowFromSheet(regSheet, teamCode) : 0;

    var shortSheet = ss.getSheetByName(cfg.shortlistedTabName);
    var delShort = shortSheet ? deleteRowFromSheet(shortSheet, teamCode) : 0;

    return jsonResponse({
      success: true,
      deletedCount: delMain + delShort,
      teamCode: teamCode,
      message: "Removed " + teamCode + " from Google Sheets."
    });
  } finally {
    lock.releaseLock();
  }
}

function handleSyncAllRegistrations(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(25000);
  try {
    var opened = openSpreadsheetByConfig(data.sheetId);
    var ss = opened.ss;
    var cfg = opened.cfg;
    var headers = data.headers || [];
    var rows = data.rows || [];
    var shortlistedRows = data.shortlistedRows || [];

    var mainCount = writeFullTabData(ss, cfg.tabName, headers, rows, true);
    var shortCount = writeFullTabData(ss, cfg.shortlistedTabName, headers, shortlistedRows, false);

    return jsonResponse({
      success: true,
      totalSynced: mainCount,
      shortlistedSynced: shortCount,
      sheetUrl: ss.getUrl(),
      message: "Synced " + mainCount + " team(s) to '" + cfg.tabName + "' and " + shortCount + " finalist(s) to '" + cfg.shortlistedTabName + "'."
    });
  } finally {
    lock.releaseLock();
  }
}

/**
 * INSTALLABLE ON-EDIT TRIGGER (Two-Way Sync: Google Sheets -> Website DB & Sibling Tab)
 * Installed automatically by testPermissions().
 */
function onSheetEditTrigger(e) {
  if (!e || !e.range) return;

  var sheet = e.range.getSheet();
  var sheetName = sheet.getName();
  var cfg = getBridgeConfig();

  if (sheetName !== cfg.tabName && sheetName !== cfg.shortlistedTabName) {
    return;
  }

  var startRow = e.range.getRow();
  var numRows = e.range.getNumRows();
  var startCol = e.range.getColumn();
  var numCols = e.range.getNumColumns();

  // Ignore header row edits
  if (startRow === 1 && numRows === 1) return;
  // Protect immutable Team Code (Col 2) from accidental single-cell edits
  if (numCols === 1 && startCol === 2 && startRow >= 2) {
    if (e.oldValue !== undefined) {
      e.range.setValue(e.oldValue);
    }
    return;
  }
  // Ignore pure S.No (Col 1) or Registration Date & Time (Col 14) single-col edits
  if (numCols === 1 && (startCol === 1 || startCol === 14)) return;

  if (!cfg.syncWebhookUrl) {
    Logger.log("Two-way sync skipped: SYNC_WEBHOOK_URL is not configured yet.");
    return;
  }

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(20000)) return;

  try {
    var ss = sheet.getParent();
    var endRow = Math.min(startRow + numRows - 1, sheet.getLastRow());
    var maxSyncRows = 15; // Guard against massive accidental sheet pastes
    var processed = 0;

    for (var r = Math.max(startRow, 2); r <= endRow && processed < maxSyncRows; r++) {
      var rowValues = sheet.getRange(r, 1, 1, 14).getValues()[0];
      var teamCode = String(rowValues[1] || "").trim();
      if (!teamCode) continue;
      processed++;

      var payload = {
        secret: cfg.syncSecret,
        sourceSheet: sheetName,
        teamCode: teamCode,
        row: rowValues
      };

      var resp = UrlFetchApp.fetch(cfg.syncWebhookUrl, {
        method: "post",
        contentType: "application/json",
        payload: JSON.stringify(payload),
        muteHttpExceptions: true
      });

      var statusCode = resp.getResponseCode();
      var bodyText = resp.getContentText();
      var parsed = null;
      try {
        parsed = JSON.parse(bodyText);
      } catch (jsonErr) { }

      if (statusCode === 200 && parsed && parsed.success) {
        if (parsed.headers && parsed.registrationsRows && parsed.shortlistedRows) {
          writeFullTabData(ss, cfg.tabName, parsed.headers, parsed.registrationsRows, true);
          writeFullTabData(ss, cfg.shortlistedTabName, parsed.headers, parsed.shortlistedRows, false);
        }
      } else if (parsed && !parsed.success) {
        Logger.log("Sheet->DB sync rejected for " + teamCode + ": " + (parsed.message || parsed.detail || bodyText));
        if (parsed.headers && parsed.registrationsRows && parsed.shortlistedRows) {
          writeFullTabData(ss, cfg.tabName, parsed.headers, parsed.registrationsRows, true);
          writeFullTabData(ss, cfg.shortlistedTabName, parsed.headers, parsed.shortlistedRows, false);
        }
      } else {
        Logger.log("Sheet->DB HTTP " + statusCode + " for " + teamCode + ": " + bodyText.substring(0, 200));
      }
    }
  } catch (err) {
    Logger.log("onSheetEditTrigger error: " + err);
  } finally {
    lock.releaseLock();
  }
}

function installOnEditTriggerIfNeeded(ss) {
  if (!ss) return false;
  var ssId = ss.getId();
  var triggers = ScriptApp.getProjectTriggers();
  var hasMatching = false;

  for (var i = 0; i < triggers.length; i++) {
    var t = triggers[i];
    if (t.getHandlerFunction() === "onSheetEditTrigger") {
      if (t.getTriggerSourceId() === ssId) {
        hasMatching = true;
      } else {
        ScriptApp.deleteTrigger(t);
      }
    }
  }

  if (!hasMatching) {
    ScriptApp.newTrigger("onSheetEditTrigger")
      .forSpreadsheet(ss)
      .onEdit()
      .create();
    return true;
  }
  return false;
}

function doGet(e) {
  return jsonResponse({
    status: "online",
    version: "4.0",
    service: "ANTROTHON'27 Multi-Folder Drive + Two-Way Google Sheets Sync Webhook",
    timestamp: new Date().toISOString()
  });
}

function testSheetsPermissions() {
  var cfg = getBridgeConfig();
  var ss = SpreadsheetApp.openById(cfg.sheetId);
  Logger.log("SUCCESS: Opened Target Google Sheet: " + ss.getName() + " (" + ss.getUrl() + ")");

  var createdTrigger = installOnEditTriggerIfNeeded(ss);
  Logger.log(createdTrigger
    ? "SUCCESS: Installed automatic 2-way onEdit trigger for live sheet edits!"
    : "SUCCESS: Automatic 2-way onEdit trigger is already active."
  );

  // Trigger UrlFetchApp scope authorization safely so 2-way onEdit webhooks work
  if (cfg.syncWebhookUrl) {
    try {
      var res = UrlFetchApp.fetch(cfg.syncWebhookUrl, { method: "get", muteHttpExceptions: true });
      Logger.log("SUCCESS: Two-way backend webhook reachable (HTTP " + res.getResponseCode() + ").");
    } catch (netErr) {
      Logger.log("Note: UrlFetchApp authorized; backend probe note: " + netErr);
    }
  }
}

/**
 * ONE-CLICK AUTHORIZATION & TWO-WAY SYNC SETUP
 * Run this once in the Apps Script editor after saving!
 */
function testPermissions() {
  try {
    var testContent = "ANTROTHON'27 Test Probe - Authorization Success!";
    var blob = Utilities.newBlob(testContent, "text/plain", "ANTROTHON_Auth_Test.txt");

    var folderId = "11SqDrgMl6Am3v5ObghmzkUo_UCotAnYb";
    var folder = null;
    try {
      folder = DriveApp.getFolderById(folderId);
    } catch (e) {
      folder = DriveApp.getRootFolder();
    }

    var file = folder.createFile(blob);
    try {
      file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
      Logger.log("SUCCESS: Drive permissions + public sharing verified: " + file.getUrl());
    } catch (shareErr) {
      Logger.log("SUCCESS: Drive upload verified (public link sharing skipped due to Workspace/folder policy): " + file.getUrl());
    }
  } catch (driveErr) {
    Logger.log("ERROR in Drive probe: " + driveErr + " (Check OAuth Drive permission checkbox or Workspace Drive SDK access)");
  }

  testSheetsPermissions();
}

function testUpload() {
  return testPermissions();
}
