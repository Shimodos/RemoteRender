-- Remote Render a0.001 -- installer of the panel
-- 1) Copies remote_render.py into <userscripts>\python (a directory searched by
--    python.ExecuteFile, per Autodesk docs "Executing Python from MAXScript").
-- 2) Copies the multi-resolution PNG icons into <usericons>\Dark|Light.
-- 3) Defines a macroScript; evaluating the definition (re)writes
--    "AD Tools-RemoteRender.mcr" in the usermacros folder, per Autodesk docs
--    "Defining Macro Scripts".
(
    local srcDir  = getFilenamePath (getThisScriptFilename())
    local srcFile = srcDir + "remote_render.py"
    -- Run straight from the repository: the script sits in ..\..\src.
    if not (doesFileExist srcFile) do srcFile = srcDir + "..\\..\\src\\remote_render.py"

    local pyDir = (getDir #userScripts) + "\\python"
    if not (doesFileExist pyDir) do makeDir pyDir all:true

    local dstFile = pyDir + "\\remote_render.py"
    -- Only once the source is known to be there: a failed install must not
    -- take the installed copy away.
    if (doesFileExist srcFile) and (doesFileExist dstFile) do deleteFile dstFile

    -- Toolbar icons: 3ds Max finds them by iconName in <usericons>\Dark|Light.
    for theme in #("Dark", "Light") do
    (
        local dstIconDir = (getDir #userIcons) + "\\" + theme
        if not (doesFileExist dstIconDir) do makeDir dstIconDir all:true
        for sz in #(24, 30, 36, 48) do
        (
            local iconFile = "RemoteRender_" + (sz as string) + ".png"
            local srcIcon  = srcDir + "icons\\" + theme + "\\" + iconFile
            local dstIcon  = dstIconDir + "\\" + iconFile
            if doesFileExist srcIcon do
            (
                if doesFileExist dstIcon do deleteFile dstIcon
                copyFile srcIcon dstIcon
            )
        )
    )

    if (doesFileExist srcFile) and (copyFile srcFile dstFile) then
    (
        macroScript RemoteRender
        category:"AD Tools"
        toolTip:"Remote Render (Python)"
        buttonText:"Remote Render"
        iconName:"RemoteRender"
        (
            python.ExecuteFile ((getDir #userScripts) + "\\python\\remote_render.py")
        )

        messageBox ("Remote Render a0.001 installed.\n\n" +
                    "Script copied to:\n" + dstFile + "\n\n" +
                    "Customize > Customize User Interface > Toolbars,\n" +
                    "Category: \"AD Tools\", drag \"Remote Render\" onto a toolbar.") \
                   title:"Remote Render"
    )
    else
        messageBox ("Install FAILED: could not copy\n" + srcFile + "\nto\n" + dstFile) \
                   title:"Remote Render"
)
