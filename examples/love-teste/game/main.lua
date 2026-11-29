-- portbench love-teste: desenha, mostra os botões e toca um bipe. START + BACK sai.
local held, last, t, beep = {}, "(nenhum)", 0, nil
local shot = os.getenv("PORTBENCH_SHOT")   -- segundos até salvar shot.png na pasta de dados
local BTN = {"dpup","dpdown","dpleft","dpright","a","b","x","y","leftshoulder","rightshoulder","back","start","guide"}
local AX = {"leftx","lefty","rightx","righty","triggerleft","triggerright"}
-- O SDL nomeia os 4 botões da direita pela POSIÇÃO do controle do Xbox (a = baixo). Em aparelhos no layout da
-- Nintendo (Anbernic, Miyoo, TrimUI...), as etiquetas ficam trocadas: o botão de baixo é o B, o da direita o A.
-- O CFW decide se mapeia por posição (KNULLI) ou por etiqueta; por isso a tela mostra os dois nomes.
local POS = {a = "baixo", b = "direita", x = "esquerda", y = "cima"}
local NINTENDO = {a = "B", b = "A", x = "Y", y = "X"}
local function names(b)
  if POS[b] then return b .. " (" .. POS[b] .. "; " .. NINTENDO[b] .. " no Nintendo)" end
  return b
end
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

-- índice bruto do botão (bN do gamecontrollerdb), pelo mapeamento do próprio controle: o evento de joystick chega
-- depois do de gamepad, e guardá-lo mostraria o do aperto anterior
local function rawname(j, b)
  local ok, kind, idx, hat = pcall(j.getGamepadMapping, j, b)
  if not ok or not kind then return "?" end
  if kind == "button" then return "b" .. (idx - 1) end   -- o Love conta de 1
  if kind == "hat" then return "h" .. (idx - 1) .. "." .. tostring(hat) end
  return "a" .. (idx - 1)
end

function love.gamepadpressed(j, b)
  local raw = rawname(j, b)
  held[b], last = true, names(b) .. " · bruto " .. raw
  log("apertou:", b, POS[b] and ("posição " .. POS[b] .. ", etiqueta Nintendo " .. NINTENDO[b]) or "", "bruto " .. raw)
  if beep then beep:stop() beep:play() end
  if held.start and held.back then love.event.quit() end
end

function love.gamepadreleased(j, b) held[b] = nil end

-- eixos (analógicos e os gatilhos L2/R2, que no SDL são eixos e não botões): registra quando passam da metade
local axis_state = {}
function love.gamepadaxis(j, a, v)
  local s = v > 0.5 and "+" or (v < -0.5 and "-" or "0")
  if s ~= (axis_state[a] or "0") then
    axis_state[a] = s
    if s ~= "0" then
      local ok, kind, idx = pcall(j.getGamepadMapping, j, a)
      local r = ok and kind and ((kind == "button" and "b" or "a") .. (idx - 1)) or "?"
      last = a .. s .. " · bruto " .. r
      log("eixo:", a .. s, "bruto " .. r)
      if beep then beep:stop() beep:play() end
    end
  end
end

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
  g.print("ultimo botao: " .. last, 16, h - 46)
  g.print("a b x y do SDL = posicao do Xbox;  * = etiqueta Nintendo     START + BACK sai", 16, h - 28)
  for i, b in ipairs(BTN) do
    local x, y = 16 + ((i - 1) % 5) * 122, h * 0.42 + math.floor((i - 1) / 5) * 40
    if held[b] then g.setColor(0.2, 0.8, 0.4) else g.setColor(0.25, 0.28, 0.36) end
    g.rectangle("fill", x, y, 114, 32, 6)
    g.setColor(1, 1, 1)
    g.print(NINTENDO[b] and (b .. " / " .. NINTENDO[b] .. "*") or b, x + 8, y + 9)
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
