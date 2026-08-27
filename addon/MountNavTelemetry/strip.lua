-- MountNavTelemetry — renders telemetry as a machine-readable pixel strip at the
-- top-left edge of the screen (PROJECT.md §3.2).
--
-- Layout, left to right, 8x8 physical-pixel blocks:
--   [MAGIC] [CAL x16] [PAYLOAD x15] [CHECKSUM]
--
-- 4 bits per channel = 12 bits per block. The decoder builds a LUT from the CAL
-- ramp, so exact on-screen values only need to be *distinguishable*, not exact.
-- Checksum = sum of payload nibbles mod 4096.
--
-- READ-ONLY by design: this addon must never send input (PROJECT.md §3.1).

local BLOCK_PX   = MountNavLayout.block_px
local CAL_BLOCKS = MountNavLayout.cal_blocks
local MAGIC      = MountNavLayout.magic

-- Open questions (PROJECT.md §7 V3): verify these IDs in the current patch.
local SPELL_SURGE_FORWARD  = 372608
local SPELL_SKYWARD_ASCENT = 372610

-- Race state auras (PROJECT.md §7 V9) - same two spell IDs across every race
-- event (confirmed empirically), so no per-race quest/spell curation needed.
local SPELL_RACE_STARTING = 375810   -- countdown, before the race actually begins
local SPELL_RACE_ONGOING  = 369968   -- race is live

------------------------------------------------------------------- layout ----

local payloadBits = 0
for _, f in ipairs(MountNavFields) do
    assert(f.bits % 4 == 0, "MountNav: field '" .. f.name .. "' bits not nibble-aligned")
    payloadBits = payloadBits + f.bits
end
local payloadNibbles = payloadBits / 4
local payloadBlocks  = math.ceil(payloadNibbles / 3)
local totalBlocks    = 1 + CAL_BLOCKS + payloadBlocks + 1

-------------------------------------------------------------------- frame ----

local strip = CreateFrame("Frame", "MountNavStrip", UIParent)
strip:SetFrameStrata("TOOLTIP")
strip:SetIgnoreParentScale(true)

-- Make 1 UI unit == 1 physical pixel so blocks are exactly 8x8 px regardless of
-- UI scale. The UI coordinate space is 768 units tall at scale 1.
local function ApplyPixelScale()
    local _, physHeight = GetPhysicalScreenSize()
    strip:SetScale(768 / physHeight)
end
ApplyPixelScale()

strip:SetPoint("TOPLEFT", UIParent, "TOPLEFT", 0, 0)
strip:SetSize(totalBlocks * BLOCK_PX, BLOCK_PX)

local blocks = {}
for i = 1, totalBlocks do
    local tex = strip:CreateTexture(nil, "OVERLAY")
    tex:SetTexture("Interface/BUTTONS/WHITE8X8")
    tex:SetSize(BLOCK_PX, BLOCK_PX)
    tex:SetPoint("TOPLEFT", strip, "TOPLEFT", (i - 1) * BLOCK_PX, 0)
    blocks[i] = tex
end

local function PaintBlock(i, n1, n2, n3)
    blocks[i]:SetColorTexture(n1 / 15, n2 / 15, n3 / 15, 1)
end

-- MAGIC and calibration ramp are static; paint once.
local function PaintStatic()
    PaintBlock(1, MAGIC[1], MAGIC[2], MAGIC[3])
    for j = 0, CAL_BLOCKS - 1 do
        PaintBlock(2 + j, j, j, j)   -- grayscale ramp, 16 nominal levels
    end
end
PaintStatic()

---------------------------------------------------------------- telemetry ----

-- Returns charge count and recharge fraction [0..1) of the next charge.
local function ReadCharges()
    if C_Spell and C_Spell.GetSpellCharges then
        local info = C_Spell.GetSpellCharges(SPELL_SURGE_FORWARD)
        if info and info.currentCharges then
            local frac = 0
            if info.currentCharges < info.maxCharges
               and info.cooldownDuration and info.cooldownDuration > 0 then
                frac = (GetTime() - info.cooldownStartTime) / info.cooldownDuration
            end
            return info.currentCharges, frac
        end
    end
    if GetSpellCharges then
        local cur, max, start, dur = GetSpellCharges(SPELL_SURGE_FORWARD)
        if cur then
            local frac = 0
            if cur < max and dur and dur > 0 then
                frac = (GetTime() - start) / dur
            end
            return cur, frac
        end
    end
    return 0, 0
end

-- Race state (PROJECT.md §7 V9). Both spell IDs are universal across every
-- race event (confirmed empirically, not curated per-race), unlike the
-- per-race quest/spell tables community race-timer addons maintain.
local function ReadRaceState()
    if not (C_UnitAuras and C_UnitAuras.GetPlayerAuraBySpellID) then
        return false, false
    end
    local starting = C_UnitAuras.GetPlayerAuraBySpellID(SPELL_RACE_STARTING) ~= nil
    local ongoing  = C_UnitAuras.GetPlayerAuraBySpellID(SPELL_RACE_ONGOING) ~= nil
    return starting, ongoing
end

-- Elapsed race time: not server-exposed (confirmed via §7 V9 research), so
-- computed the same way every community race-timer addon does it —
-- GetTime() at the ongoing-aura's rising edge, GetTime() - start per tick
-- after. Resets to 0 the instant in_race goes false.
local raceStartTime = nil

local function ReadRaceTime(inRace)
    if not inRace then
        raceStartTime = nil
        return 0
    end
    if raceStartTime == nil then
        raceStartTime = GetTime()
    end
    return GetTime() - raceStartTime
end

-- WoW 12.0 "Secret Values": certain movement/combat-adjacent API returns become
-- opaque numbers on combat entry (arithmetic on them raises, by design — an
-- anti-automation measure). issecretvalue() is the sanctioned way to test for
-- this without touching the value itself. We degrade to the last known-good
-- reading rather than crash the tick (PROJECT.md §8: degrade, don't raise),
-- and log the first occurrence per field so the affected field(s) are known
-- rather than guessed.
local lastGood = {}
local secretSeen = {}

local function Desecret(name, value, fallback)
    if value ~= nil and issecretvalue and issecretvalue(value) then
        if not secretSeen[name] then
            secretSeen[name] = true
            MountNavLog("|cffffb020secret value|r on '%s' — falling back to last-known reading", name)
        end
        return lastGood[name] or fallback
    end
    if value ~= nil then lastGood[name] = value end
    return value ~= nil and value or fallback
end

local seq = -1

local function ReadTelemetry()
    seq = (seq + 1) % 65536

    -- NB: UnitPosition returns posY, posX, posZ, instanceID — in that order.
    -- z is not read: always 0 in the open world (PROJECT.md §3.1, lost data).
    local py, px = UnitPosition("player")
    px = Desecret("x", px, 0)
    py = Desecret("y", py, 0)

    -- API facing: radians, 0 = north, counterclockwise. We store compass degrees.
    local facingRad = Desecret("facing_rad", GetPlayerFacing(), nil)
    local facing = facingRad and (360 - math.deg(facingRad)) % 360 or 0

    local isGliding, canGlide, forwardSpeed = false, false, 0
    if C_PlayerInfo and C_PlayerInfo.GetGlidingInfo then
        isGliding, canGlide, forwardSpeed = C_PlayerInfo.GetGlidingInfo()
    end
    forwardSpeed = Desecret("glide_speed", forwardSpeed, 0)
    local groundSpeed = Desecret("ground_speed", GetUnitSpeed("player"), 0)

    local charges, chargeFrac = ReadCharges()
    local raceStarting, inRace = ReadRaceState()
    local raceTime = ReadRaceTime(inRace)

    return {
        seq          = seq,
        x            = px or 0,
        y            = py or 0,
        facing       = facing,
        glide_speed  = forwardSpeed or 0,
        ground_speed = groundSpeed or 0,
        charges      = charges,
        charge_frac  = chargeFrac,
        is_gliding   = isGliding or false,
        can_glide    = canGlide or false,
        is_flying    = IsFlying() or false,
        is_falling   = IsFalling() or false,
        in_race       = inRace,
        race_starting = raceStarting,
        race_time     = raceTime,
        ring_index    = 0,       -- always 0: no addon API exposes checkpoint
                                 -- progress (PROJECT.md 7 V9). The field stays
                                 -- in the strip because removing it would change
                                 -- the wire layout and break every recorded
                                 -- episode; it is not a pending feature.
        game_time     = GetTime(),  -- client clock; lets the recorder reconstruct
                                     -- real in-game frame timing (PROJECT.md §7 V8)
    }
end

----------------------------------------------------------------- encoding ----

local function Quantize(value, bits, scale, offset)
    local q = math.floor((value - offset) / scale + 0.5)
    local maxv = 2 ^ bits - 1
    if q < 0 then q = 0 elseif q > maxv then q = maxv end
    return q
end

local nibbles = {}

local function PushBits(value, bits)
    for shift = bits - 4, 0, -4 do
        nibbles[#nibbles + 1] = math.floor(value / 2 ^ shift) % 16
    end
end

local function EncodePayload(t)
    for i = #nibbles, 1, -1 do nibbles[i] = nil end

    for _, f in ipairs(MountNavFields) do
        if f.kind == "flags" then
            local v = 0
            for i, flagName in ipairs(f.flags) do
                if t[flagName] then v = v + 2 ^ (i - 1) end
            end
            PushBits(v, f.bits)
        elseif f.kind == "charges" then
            local count = math.min(t.charges or 0, 15)
            local frac  = math.min(math.floor((t.charge_frac or 0) * 16), 15)
            PushBits(count * 16 + frac, f.bits)
        else
            PushBits(Quantize(t[f.name] or 0, f.bits, f.scale, f.offset), f.bits)
        end
    end

    -- pad the last block if the nibble count isn't a multiple of 3
    while #nibbles % 3 ~= 0 do nibbles[#nibbles + 1] = 0 end
end

local function PaintPayload()
    local checksum = 0
    for b = 0, payloadBlocks - 1 do
        local n1 = nibbles[b * 3 + 1] or 0
        local n2 = nibbles[b * 3 + 2] or 0
        local n3 = nibbles[b * 3 + 3] or 0
        checksum = checksum + n1 + n2 + n3
        PaintBlock(1 + CAL_BLOCKS + 1 + b, n1, n2, n3)
    end
    checksum = checksum % 4096
    PaintBlock(totalBlocks,
        math.floor(checksum / 256) % 16,
        math.floor(checksum / 16) % 16,
        checksum % 16)
end

---------------------------------------------------------------- debug HUD ----

-- Human-readable HUD for eyeballing decoder output. Anchored bottom-left, i.e.
-- OUTSIDE the capture crop (which hugs the top edge) — PROJECT.md §3.3.
local hud = strip:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
hud:SetPoint("BOTTOMLEFT", UIParent, "BOTTOMLEFT", 10, 10)
hud:SetJustifyH("LEFT")

-- Off by default: outside the capture crop (PROJECT.md §3.3) so it never
-- affects the pipeline, but it's a wall of text over the game view during
-- normal play/recording. `/mnav` toggles it on for debugging.
local hudVisible = false
hud:SetShown(hudVisible)
local hudAccum = 0

SLASH_MOUNTNAV1 = "/mnav"
SlashCmdList.MOUNTNAV = function()
    hudVisible = not hudVisible
    hud:SetShown(hudVisible)
    MountNavLog("HUD %s", hudVisible and "shown" or "hidden")
end

local function UpdateHud(t, elapsed)
    hudAccum = hudAccum + elapsed
    if not hudVisible or hudAccum < 0.1 then return end
    hudAccum = 0
    hud:SetText(string.format(
        "MountNav #%d\nx %.2f  y %.2f\nfacing %.1f°\n" ..
        "glide %.2f  ground %.2f\ncharges %d + %.2f\nglide=%s fly=%s fall=%s",
        t.seq, t.x, t.y, t.facing,
        t.glide_speed, t.ground_speed, t.charges, t.charge_frac,
        tostring(t.is_gliding), tostring(t.is_flying), tostring(t.is_falling)))
end

-------------------------------------------------------------- diagnostics ----

-- One-shot API availability report, written to the /mnavlog window at login.
-- This is how §7's open questions get answered empirically.
local function LogDiagnostics()
    local version, build, _, interface = GetBuildInfo()
    MountNavLog("client %s (%s), interface %s", version, build, tostring(interface))

    local py, px, _, inst = UnitPosition("player")
    MountNavLog("UnitPosition: x=%s y=%s instance=%s",
        tostring(px), tostring(py), tostring(inst))
    MountNavLog("GetPlayerFacing: %s", tostring(GetPlayerFacing()))

    MountNavLog("C_PlayerInfo.GetGlidingInfo: %s",
        (C_PlayerInfo and C_PlayerInfo.GetGlidingInfo) and "present" or "MISSING")

    if C_Spell and C_Spell.GetSpellCharges then
        local info = C_Spell.GetSpellCharges(SPELL_SURGE_FORWARD)
        MountNavLog("C_Spell.GetSpellCharges(%d): %s", SPELL_SURGE_FORWARD,
            info and string.format("%d/%d", info.currentCharges, info.maxCharges) or "nil")
    else
        MountNavLog("C_Spell.GetSpellCharges: MISSING")
    end

    MountNavLog("strip: %d blocks (%d px), payload %d bits",
        totalBlocks, totalBlocks * BLOCK_PX, payloadBits)
end

--------------------------------------------------------------------- loop ----

local function Tick(elapsed)
    local t = ReadTelemetry()
    EncodePayload(t)
    PaintPayload()
    UpdateHud(t, elapsed)
end

-- OnUpdate so the strip reflects the current game frame (PROJECT.md §3.2).
-- Errors are trapped and surfaced in the /mnavlog window instead of being
-- swallowed (or spamming) depending on client error settings.
strip:SetScript("OnUpdate", function(_, elapsed)
    local ok, err = pcall(Tick, elapsed)
    if not ok then MountNavError(err) end
end)

strip:RegisterEvent("PLAYER_LOGIN")
-- Re-apply pixel scale if resolution or UI scale changes.
strip:RegisterEvent("DISPLAY_SIZE_CHANGED")
strip:RegisterEvent("UI_SCALE_CHANGED")
strip:SetScript("OnEvent", function(_, event)
    if event == "PLAYER_LOGIN" then
        ApplyPixelScale()
        local ok, err = pcall(LogDiagnostics)
        if not ok then MountNavError(err) end
    else
        ApplyPixelScale()
    end
end)