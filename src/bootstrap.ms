-- RemoteRender bootstrap: runs inside 3ds Max, started by Render-Scene.ps1.
--
-- 1. opens the scene named in RR_SCENE (never saves it);
-- 2. opens the Pulze Scene Manager window;
-- 3. reports each step as a flag file in RR_RUN_DIR;
-- 4. quits 3ds Max when quit.flag appears in RR_RUN_DIR.
--
-- The render itself is started from outside, by pressing Batch Render in the Scene Manager window.

global rrTimer
global rrState = "init"
global rrScene = systemTools.getEnvVariable "RR_SCENE"
global rrRunDir = systemTools.getEnvVariable "RR_RUN_DIR"

fn rrFlag name text =
(
	local f = createFile (rrRunDir + "\\" + name)
	format "%\n" text to:f
	close f
)

fn rrTick s e =
(
	if rrState == "init" then
	(
		rrState = "loading"
		rrTimer.Stop()

		local loaded = false
		local problem = ""
		try (loaded = loadMaxFile rrScene quiet:true useFileUnits:true)
		catch (problem = getCurrentException())

		if not loaded then
		(
			rrFlag "load_failed.flag" problem
			rrState = "failed"
		)
		else
		(
			local started = false
			try (started = startSceneManager())
			catch (problem = getCurrentException())

			if started then
			(
				rrFlag "sm_started.flag" maxFileName
				rrState = "running"
			)
			else
			(
				rrFlag "sm_failed.flag" problem
				rrState = "failed"
			)
		)

		rrTimer.Interval = 2000
		rrTimer.Start()
	)
	else
	(
		if doesFileExist (rrRunDir + "\\quit.flag") do
		(
			rrTimer.Stop()
			quitMax quiet:true
		)
	)
)

if rrScene == undefined or rrRunDir == undefined then
(
	format "RemoteRender: RR_SCENE / RR_RUN_DIR are not set, nothing to do\n"
)
else
(
	rrTimer = dotNetObject "System.Windows.Forms.Timer"
	rrTimer.Interval = 3000
	dotNet.addEventHandler rrTimer "Tick" rrTick
	rrTimer.Start()
)
