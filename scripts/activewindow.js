// KWin script: print the resourceClass of the currently focused window.
const client = workspace.activeWindow;
if (client) {
    const rc = client.resourceClass || client.windowClass || client.desktopFileName || "";
    console.log("VISIONIME_RC=" + rc);
} else {
    console.log("VISIONIME_RC=");
}
