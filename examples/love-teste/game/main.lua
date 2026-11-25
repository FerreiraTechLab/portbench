-- portbench love-teste: desenha, mostra os botões e toca um bipe. START + BACK sai.
local held, last, t, beep = {}, "(nenhum)", 0, nil
local shot = os.getenv("PORTBENCH_SHOT")   -- segundos até salvar shot.png na pasta de dados
local BTN = {"dpup","dpdown","dpleft","dpright","a","b","x","y","leftshoulder","rightshoulder","back","start","guide"}
local AX = {"leftx","lefty","rightx","righty","triggerleft","triggerright"}
local info

local function log(...) print("[love-teste]", ...) io.stdout:flush() end

function love.load()
  local n, v, vendor, dev = love.graphics.getRendererInfo()
  info = n .. " | " .. dev
  log("renderer:", n, v, vendor, dev)
  log("janela:", love.graphics.getDimensions())
  for _, j in ipairs(love.joystick.getJoysticks()) do
    log("joystick:", j:getName(), j:getGUID(), "gamepad=" .. tostring(j:isGamepad()))
  end
  local rate, len = 22050, 0.1
  local d = love.sound.newSoundData(rate * len, rate, 16, 1)
  for i = 0, d:getSampleCount() - 1 do d:setSample(i, 0.2 * math.sin(2 * math.pi * 660 * i / rate)) end
  local ok, s = pcall(love.audio.newSource, d)
  if ok then beep = s else log("audio indisponivel:", s) end
end

function love.gamepadpressed(j, b)
  held[b], last = true, b
  log("apertou:", b)
  if beep then beep:stop() beep:play() end
  if held.start and held.back then love.event.quit() end
end

function love.gamepadreleased(j, b) held[b] = nil end

function love.update(dt)
  t = t + dt
  if shot and t > tonumber(shot) then
    shot = nil
    love.graphics.captureScreenshot("shot.png")
    log("fps:", love.timer.getFPS())
  end
end

function love.draw()
  local g, w, h = love.graphics, love.graphics.getDimensions()
  g.clear(0.08, 0.10, 0.16)
  g.setColor(1, 0.75, 0.2)
  g.circle("fill", w / 2 + math.cos(t * 2) * w * 0.3, h * 0.24 + math.sin(t * 4) * 30, 24)
  g.setColor(1, 1, 1)
  g.print("portbench love-teste   " .. love.timer.getFPS() .. " FPS", 16, 12)
  g.print(info, 16, 30)
  g.print("ultimo botao: " .. last .. "      START + BACK sai", 16, h - 28)
  for i, b in ipairs(BTN) do
    local x, y = 16 + ((i - 1) % 5) * 122, h * 0.42 + math.floor((i - 1) / 5) * 40
    if held[b] then g.setColor(0.2, 0.8, 0.4) else g.setColor(0.25, 0.28, 0.36) end
    g.rectangle("fill", x, y, 114, 32, 6)
    g.setColor(1, 1, 1)
    g.print(b, x + 8, y + 9)
  end
  local j = love.joystick.getJoysticks()[1]
  for i, a in ipairs(AX) do
    local v = j and j:isGamepad() and j:getGamepadAxis(a) or 0
    local x, y = 16 + ((i - 1) % 3) * 204, h * 0.70 + math.floor((i - 1) / 3) * 40
    g.setColor(0.25, 0.28, 0.36) g.rectangle("fill", x, y + 16, 196, 8)
    g.setColor(0.3, 0.6, 1) g.rectangle("fill", x + 98, y + 16, 98 * v, 8)
    g.setColor(1, 1, 1) g.print(a, x, y)
  end
end
