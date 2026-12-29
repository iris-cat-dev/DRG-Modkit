-- Installed only in the disposable, solo diagnostic copy. Never loaded by the packaged mod.
local folder = '@USER@/'
local entries = {@ENTRIES@}
local last, busy, quitting = '', false, false
local actor, camera
local function valid(obj) return obj and obj:IsValid() end
local function name(obj) return valid(obj) and obj:GetFName():ToString() or '-' end
local function asset(path)
    local obj = StaticFindObject(path)
    if valid(obj) then return obj end
    return StaticFindObject('/Script/AssetRegistry.Default__AssetRegistryHelpers'):GetAsset({ObjectPath=FName(path,EFindName.FNAME_Add)})
end

-- A local animation preview using stock meshes. Never travel, possess a pawn,
-- replace a login widget or change a save to preview a clip.
local stage
local function newStage(world)
    local clip = asset('@MOTION@')
    assert(valid(clip), 'this PAK has no A_Motion')
    local function spawn(class, pos, rot)
        local obj = world:SpawnActor(StaticFindObject('/Script/Engine.' .. class), pos, rot or {})
        assert(valid(obj), class .. ' unavailable')
        return obj
    end
    local parts = {}
    for _, path in ipairs({'Heads/SK_Vanity_Head001', 'Armor/SK_Vanity_ArmorScout001new',
                           'Eyebrows/SK_Vanity_Eyebrows001_FuzzySlugs', 'Headwear/SK_Vanity_Headwear_Headset01'}) do
        local mesh = asset('/Game/Character/Vanity2/' .. path .. '.' .. path:match('[^/]+$'))
        assert(valid(mesh), path .. ' unavailable')
        local actor = spawn('SkeletalMeshActor', {X=0, Y=0, Z=10000}, {Pitch=0,Yaw=-90,Roll=0})
        local part = actor.SkeletalMeshComponent
        part:SetCollisionEnabled(0)
        part:SetSkeletalMesh(mesh, true)
        part.VisibilityBasedAnimTickOption = 0
        parts[#parts+1] = part
    end
    local colors = '/Game/Character/Vanity2/Armor/Paintjobs_ArmorDefaults/'
    local armor = parts[2]
    for slot = 0, armor:GetNumMaterials()-1 do
        local paint = 'M_Scout_PJ_MK1Default' .. (slot == 0 and '' or '_Cloth')
        local material = asset(colors .. paint .. '.' .. paint)
        assert(valid(material), 'stock paintjob unavailable')
        armor:SetMaterial(slot, material)
    end
    for _, pos in ipairs({{X=120,Y=100,Z=10180}, {X=110,Y=-130,Z=10120}, {X=-80,Y=45,Z=10215}}) do
        local light = spawn('PointLight', pos).LightComponent
        light:SetMobility(2)
        light:SetIntensity(10500)
    end
    -- Include the raised fingertips and boots, not just the idle mesh bounds.
    local capture = spawn('SceneCapture2D', {X=276,Y=0,Z=10089}, {Pitch=0,Yaw=180,Roll=0}).CaptureComponent2D
    local lib = StaticFindObject('/Script/Engine.Default__KismetRenderingLibrary')
    local image = lib:CreateRenderTarget2D(world, 640, 640, 2, {R=0,G=0,B=0,A=1}, false)
    assert(valid(image), 'no render target')
    capture.FOVAngle = 48
    capture.CaptureSource = 3
    capture.bCaptureEveryFrame = false
    capture.bCaptureOnMovement = false
    capture.TextureTarget = image
    return {parts=parts, clip=clip, lib=lib, image=image, capture=capture}
end

local function render(world, command, id)
    if command == 'motion' then
        assert('@MOTION@' ~= '', 'no animation declared')
        stage = stage or newStage(world)
        for _, part in ipairs(stage.parts) do part:PlayAnimation(stage.clip, true) end
        return stage.clip:GetFullName() .. ' on ' .. name(stage.parts[2].SkeletalMesh)
    end
    assert(stage and valid(stage.capture) and stage.parts[1]:IsPlaying(), 'preview is not playing')
    stage.capture:CaptureScene()
    stage.lib:ExportRenderTarget(world, stage.image, folder, id .. '.png')
    local wrist = stage.parts[1]:GetSocketLocation(FName('Dwarf_ArmRHand'))
    return string.format('position=%.3f wrist=%.1f,%.1f,%.1f', stage.parts[1]:GetPosition(), wrist.X,wrist.Y,wrist.Z)
end

local function handle(command, id)
    local viewport = FindFirstOf('GameViewportClient')
    local world = valid(viewport) and viewport:GetWorld()
    local game = StaticFindObject('/Script/Engine.Default__GameplayStatics')
    if not valid(world) or not valid(game) then
        assert(command == 'state', 'viewport not ready')
        return 'loading'
    end
    local map = game:GetCurrentLevelName(world, true):ToString()
    if command == 'motion' or command == 'frame' then
        assert(map == 'LVL_StartingScreen', 'motion preview needs the start screen')
        return render(world, command, id)
    end
    local pc = game:GetPlayerController(world, 0)
    local player = game:GetPlayerPawn(world, 0)
    if command == 'state' then
        if map == 'LVL_Procedural' and valid(player) and player:IsA('/Script/FSD.PlayerCharacter') then
            local item = player:GetEquippedItem()
            return map .. ' playable ' .. name(player) .. ' item=' .. name(item) .. ' entry=' .. name(actor) .. ' montage=' .. name(player:GetCurrentMontage())
        end
        return map .. ' ' .. name(player)
    elseif command == 'init' then
        local entry = entries[map]
        assert(entry and valid(player) and player:IsA('/Script/FSD.PlayerCharacter'), 'wrong level or no entry')
        local cls = asset(entry)
        assert(valid(cls), 'entry class not loaded')
        actor = valid(actor) and actor or game:GetActorOfClass(world, cls)
        if not valid(actor) then actor = world:SpawnActor(cls, {}, {}) end
        assert(valid(actor), 'failed to spawn entry')
        return actor:GetFullName()
    elseif command == 'quit' then
        assert(valid(pc), 'no controller to quit')
        quitting = true
        return 'quitting'
    elseif command == 'third_person' or command == 'first_person' or command == 'front_camera' then
        assert(valid(pc) and valid(player) and player:IsA('/Script/FSD.PlayerCharacter'), 'player not ready')
        pc:SetViewTargetWithBlend(player, 0, 0, 0, false)
        if valid(camera) then camera:K2_DestroyActor(); camera = nil end
        player:SetCameraMode(command == 'first_person' and 0 or 1)
        if command == 'front_camera' then
            local point = player:K2_GetActorLocation()
            local yaw = player:K2_GetActorRotation().Yaw + 20
            local a = math.rad(yaw)
            local pos = {X=point.X+math.cos(a)*195, Y=point.Y+math.sin(a)*195, Z=point.Z+48}
            camera = world:SpawnActor(StaticFindObject('/Script/Engine.CameraActor'), pos, {Pitch=-10,Yaw=yaw+180,Roll=0})
            assert(valid(camera), 'camera unavailable')
            pc:SetViewTargetWithBlend(camera, 0, 0, 0, false)
        end
        return command
    end
    error('unsupported probe command')
end

local function process()
    local file = io.open(folder .. 'SceneProbe.request', 'rb')
    if not file then return end
    local line = file:read(128) or ''
    file:close()
    local id, command = line:match('^([0-9a-f]+) ([a-z_]+)%s*$')
    if not id or #id ~= 32 or id == last then return end
    last = id
    local ok, value = pcall(handle, command, id)
    local filename = folder .. 'SceneProbe.reply'
    local reply = assert(io.open(filename .. '.tmp', 'wb'))
    reply:write(id, ok and ' ok ' or ' error ', tostring(value):gsub('[\r\n]', ' '):sub(1,4000), '\n')
    reply:close()
    os.remove(filename)
    assert(os.rename(filename .. '.tmp', filename))
    if quitting then
        ExecuteWithDelay(200, function()
            ExecuteInGameThread(function()
                local world = FindFirstOf('GameViewportClient'):GetWorld()
                local controller = StaticFindObject('/Script/Engine.Default__GameplayStatics'):GetPlayerController(world, 0)
                StaticFindObject('/Script/Engine.Default__KismetSystemLibrary'):QuitGame(world, controller, 0, false)
            end)
        end)
    end
end

LoopAsync(20, function()
    if quitting then return true end
    if not busy then
        busy = true
        ExecuteInGameThread(function()
            local ok, message = pcall(process)
            if not ok then print('Lab probe: ' .. tostring(message)) end
            busy = false
        end)
    end
    return false
end)
