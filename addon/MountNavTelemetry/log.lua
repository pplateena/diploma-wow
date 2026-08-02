-- MountNavTelemetry — in-game log window. Toggle with /mnavlog.
-- Captures addon errors and startup diagnostics so debugging doesn't depend on
-- the client's script-error display settings. Auto-opens on the first error.

local win = CreateFrame("Frame", "MountNavLogWindow", UIParent, "BackdropTemplate")
win:SetSize(520, 280)
win:SetPoint("CENTER")
win:SetBackdrop({ bgFile = "Interface/BUTTONS/WHITE8X8" })
win:SetBackdropColor(0, 0, 0, 0.85)
win:SetFrameStrata("DIALOG")
win:SetMovable(true)
win:EnableMouse(true)
win:RegisterForDrag("LeftButton")
win:SetScript("OnDragStart", win.StartMoving)
win:SetScript("OnDragStop", win.StopMovingOrSizing)
win:Hide()

local title = win:CreateFontString(nil, "OVERLAY", "GameFontNormal")
title:SetPoint("TOPLEFT", 8, -6)
title:SetText("MountNav log  —  /mnavlog to toggle")

local msg = CreateFrame("ScrollingMessageFrame", nil, win)
msg:SetPoint("TOPLEFT", 8, -26)
msg:SetPoint("BOTTOMRIGHT", -8, 8)
msg:SetFontObject(GameFontHighlightSmall)
msg:SetJustifyH("LEFT")
msg:SetFading(false)
msg:SetMaxLines(500)
msg:SetInsertMode("BOTTOM")
msg:EnableMouseWheel(true)
msg:SetScript("OnMouseWheel", function(self, delta)
    if delta > 0 then self:ScrollUp() else self:ScrollDown() end
end)

function MountNavLog(fmt, ...)
    local ok, text = pcall(string.format, fmt, ...)
    if not ok then text = tostring(fmt) end
    msg:AddMessage(string.format("%8.1f  %s", GetTime(), text))
end

-- Each unique error is logged once (an OnUpdate error would otherwise repeat
-- 60x per second) and pops the window open.
local seen = {}
function MountNavError(err)
    err = tostring(err)
    if not seen[err] then
        seen[err] = true
        MountNavLog("|cffff4040ERROR|r %s", err)
        win:Show()
    end
end

SLASH_MOUNTNAVLOG1 = "/mnavlog"
SlashCmdList.MOUNTNAVLOG = function() win:SetShown(not win:IsShown()) end

MountNavLog("MountNavTelemetry loaded")