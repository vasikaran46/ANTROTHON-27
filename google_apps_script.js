/**
 * ANTROTHON'27 — GOOGLE APPS SCRIPT (DRIVE UPLOADER + GOOGLE SHEETS SYNC)
 *
 * Paste this entire script into your Google Apps Script editor at:
 * https://script.google.com/
 *
 * =====================================================================
 * STEP-BY-STEP DEPLOYMENT INSTRUCTIONS:
 * =====================================================================
 * 1. Open your Apps Script project (signed in as iicpatrician@patriciancollege.ac.in).
 * 2. Delete any existing code in Code.gs and paste this ENTIRE code.
 * 3. IMPORTANT: From the function dropdown at the top, select "testPermissions" and click "Run".
 *    - Google will prompt: "Authorization Required" (now for both Google Drive & Google Sheets).
 *    - Click "Review Permissions" -> Select your account -> Click "Advanced" -> Click "Go to ... (unsafe)" -> Click "Allow".
 * 4. Deploy a New Version of the Web App:
 *    - Click the blue "Deploy" button (top right) -> "Manage deployments".
 *    - Click the pencil (Edit) icon next to your active deployment.
 *    - Under "Version", select "New version" (REQUIRED so Google runs the updated code!).
 *    - Ensure "Execute as" is set to "Me (iicpatrician@patriciancollege.ac.in)".
 *    - Ensure "Who has access" is set to "Anyone".
 *    - Click "Deploy".
 * 5. Create a Google Sheet (in Google Drive) and copy its Spreadsheet ID from the URL:
 *    https://docs.google.com/spreadsheets/d/<COPY_THIS_ID>/edit
 * 6. Add GOOGLE_SHEET_ID=<YOUR_SHEET_ID> to your local .env and Vercel Environment Variables.
 *    (Uses your existing GOOGLE_DRIVE_WEBHOOK_URL automatically, or set GOOGLE_SHEETS_WEBHOOK_URL separately.)
 */

function jsonResponse(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return jsonResponse({ success: false, error: "Empty or invalid POST body received." });
    }

    var data = JSON.parse(e.postData.contents);
    var action = data.action || "upload_file";

    if (action === "upsert_registration") {
      return handleUpsertRegistration(data);
    }
    if (action === "delete_registration") {
      return handleDeleteRegistration(data);
    }
    if (action === "sync_all_registrations") {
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
    version: "3.0"
  });
}

function extractSheetId(rawId) {
  var s = String(rawId || "").trim();
  if (!s) return "";
  var match = s.match(/\/spreadsheets\/d\/([a-zA-Z0-9-_]+)/);
  return match ? match[1] : s;
}

function openTargetSheet(rawSheetId, tabName) {
  var sheetId = extractSheetId(rawSheetId);
  var ss = null;
  if (sheetId) {
    ss = SpreadsheetApp.openById(sheetId);
  } else {
    ss = SpreadsheetApp.getActiveSpreadsheet();
  }
  if (!ss) {
    throw new Error("Target Google Sheet not found. Provide GOOGLE_SHEET_ID or bind script to a Google Sheet.");
  }

  var targetTab = String(tabName || "Registrations").trim() || "Registrations";
  var sheet = ss.getSheetByName(targetTab);
  if (!sheet) {
    var existingSheets = ss.getSheets();
    if (existingSheets.length === 1 && existingSheets[0].getLastRow() === 0 && existingSheets[0].getLastColumn() === 0) {
      sheet = existingSheets[0];
      sheet.setName(targetTab);
    } else {
      sheet = ss.insertSheet(targetTab);
    }
  }
  return { ss: ss, sheet: sheet };
}

function ensureSheetHeaders(sheet, headers) {
  if (!headers || !headers.length) return;
  var lastCol = sheet.getLastColumn();
  var lastRow = sheet.getLastRow();
  var needsHeader = lastRow === 0 || lastCol < headers.length;

  if (!needsHeader && lastCol >= headers.length) {
    var currentRow1 = sheet.getRange(1, 1, 1, headers.length).getValues()[0];
    for (var i = 0; i < headers.length; i++) {
      if (String(currentRow1[i] || "").trim() !== String(headers[i] || "").trim()) {
        needsHeader = true;
        break;
      }
    }
  }

  if (needsHeader) {
    var headerRange = sheet.getRange(1, 1, 1, headers.length);
    headerRange.setValues([headers]);
    headerRange.setFontWeight("bold");
    headerRange.setBackground("#0b0e14");
    headerRange.setFontColor("#ffd000");
    headerRange.setHorizontalAlignment("center");
    headerRange.setVerticalAlignment("middle");
    sheet.setFrozenRows(1);
    sheet.setRowHeight(1, 28);
  }
}

function sanitizeRow(row) {
  return (row || []).map(function(val) {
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

function handleUpsertRegistration(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    var target = openTargetSheet(data.sheetId, data.tabName);
    var sheet = target.sheet;
    var headers = data.headers || [];
    var row = sanitizeRow(data.row || []);
    var teamCode = String(data.teamCode || (row.length ? row[0] : "")).trim();

    if (!teamCode || !row.length) {
      return jsonResponse({ success: false, error: "teamCode and row are required." });
    }

    ensureSheetHeaders(sheet, headers);

    var lastRow = sheet.getLastRow();
    var matchedRowIndex = -1;
    if (lastRow >= 2) {
      var colA = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
      for (var i = 0; i < colA.length; i++) {
        if (String(colA[i][0] || "").trim() === teamCode) {
          matchedRowIndex = i + 2;
          break;
        }
      }
    }

    var targetRow = matchedRowIndex !== -1 ? matchedRowIndex : (Math.max(lastRow, 1) + 1);
    var range = sheet.getRange(targetRow, 1, 1, row.length);
    range.setValues([row]);
    range.setVerticalAlignment("top");
    range.setWrap(true);

    return jsonResponse({
      success: true,
      action: matchedRowIndex !== -1 ? "updated" : "inserted",
      row: targetRow,
      teamCode: teamCode,
      sheetUrl: target.ss.getUrl(),
      message: "Team " + teamCode + (matchedRowIndex !== -1 ? " updated in Google Sheets." : " added to Google Sheets.")
    });
  } finally {
    lock.releaseLock();
  }
}

function handleDeleteRegistration(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    var target = openTargetSheet(data.sheetId, data.tabName);
    var sheet = target.sheet;
    var teamCode = String(data.teamCode || "").trim();
    if (!teamCode) {
      return jsonResponse({ success: false, error: "teamCode is required." });
    }

    var lastRow = sheet.getLastRow();
    var deletedCount = 0;
    if (lastRow >= 2) {
      var colA = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
      for (var i = colA.length - 1; i >= 0; i--) {
        if (String(colA[i][0] || "").trim() === teamCode) {
          sheet.deleteRow(i + 2);
          deletedCount++;
        }
      }
    }

    return jsonResponse({
      success: true,
      deletedCount: deletedCount,
      teamCode: teamCode,
      message: deletedCount ? ("Removed " + teamCode + " from Google Sheets.") : ("Team " + teamCode + " not present in sheet.")
    });
  } finally {
    lock.releaseLock();
  }
}

function handleSyncAllRegistrations(data) {
  var lock = LockService.getScriptLock();
  lock.waitLock(25000);
  try {
    var target = openTargetSheet(data.sheetId, data.tabName);
    var sheet = target.sheet;
    var headers = data.headers || [];
    var rows = data.rows || [];

    ensureSheetHeaders(sheet, headers);

    var existingIndexByCode = {};
    var lastRow = sheet.getLastRow();
    if (lastRow >= 2) {
      var colA = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
      for (var i = 0; i < colA.length; i++) {
        var code = String(colA[i][0] || "").trim();
        if (code && !existingIndexByCode[code]) {
          existingIndexByCode[code] = i + 2;
        }
      }
    }

    var updatedCount = 0;
    var insertedRows = [];
    for (var j = 0; j < rows.length; j++) {
      var cleanRow = sanitizeRow(rows[j]);
      var rowCode = String(cleanRow[0] || "").trim();
      if (!rowCode) continue;

      if (existingIndexByCode[rowCode]) {
        var rowIdx = existingIndexByCode[rowCode];
        var existingRange = sheet.getRange(rowIdx, 1, 1, cleanRow.length);
        existingRange.setValues([cleanRow]);
        existingRange.setVerticalAlignment("top");
        existingRange.setWrap(true);
        updatedCount++;
      } else {
        insertedRows.push(cleanRow);
      }
    }

    if (insertedRows.length > 0) {
      var startRow = Math.max(sheet.getLastRow(), 1) + 1;
      var appendRange = sheet.getRange(startRow, 1, insertedRows.length, insertedRows[0].length);
      appendRange.setValues(insertedRows);
      appendRange.setVerticalAlignment("top");
      appendRange.setWrap(true);
    }

    return jsonResponse({
      success: true,
      updatedCount: updatedCount,
      insertedCount: insertedRows.length,
      totalSynced: updatedCount + insertedRows.length,
      sheetUrl: target.ss.getUrl(),
      message: "Synced " + (updatedCount + insertedRows.length) + " registration(s) to Google Sheets (" + insertedRows.length + " added, " + updatedCount + " updated)."
    });
  } finally {
    lock.releaseLock();
  }
}

function doGet(e) {
  return jsonResponse({
    status: "online",
    version: "3.0",
    service: "ANTROTHON'27 Multi-Folder Google Drive + Google Sheets Sync Webhook",
    timestamp: new Date().toISOString()
  });
}

/**
 * Verify & authorize Google Sheets permissions independently
 */
function testSheetsPermissions() {
  var tempSheet = SpreadsheetApp.create("ANTROTHON_Auth_Probe_DeleteMe");
  var tempId = tempSheet.getId();
  Logger.log("SUCCESS: Google Sheets permissions verified: " + tempSheet.getUrl());
  try {
    DriveApp.getFileById(tempId).setTrashed(true);
  } catch (trashErr) {
    Logger.log("Note: Sheets probe succeeded; delete temp probe file manually if visible: " + tempSheet.getUrl());
  }
}

/**
 * ONE-CLICK TEST & PERMISSION AUTHORIZATION FUNCTION
 * Run this once in the Apps Script editor to grant BOTH DriveApp and SpreadsheetApp permissions!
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

  // Trigger & verify SpreadsheetApp OAuth scope authorization
  testSheetsPermissions();
}

// Backward-compatible alias in case you run testUpload from the editor dropdown
function testUpload() {
  return testPermissions();
}
