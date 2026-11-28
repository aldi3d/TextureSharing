from typing import Any
import bpy
import gpu
import time
import functools
from gpu_extras.presets import draw_texture_2d

import json
from dataclasses import dataclass

try:
    from .fbs.FrameBufferSharingServer import FrameBufferSharingServer
    from .fbs.FrameBufferSharingClient import FrameBufferSharingClient
    from .fbs.FrameBufferDirectory import FrameBufferDirectory
except ModuleNotFoundError as ex:
    print(f"Could not load FrameSharingModule: {ex}")

import uuid

fb_directories = dict()
needsRedraw = False

def add_streaming_type_ndi(dirs):
    dir =  FrameBufferDirectory.create("NDI_FrameBufferDirectory", "NDI")
    dir.setup()
    dirs["NDI"] = dir

def add_streaming_type_omt(dirs):
    dir =  FrameBufferDirectory.create("OMT_FrameBufferDirectory", "OMT")
    dir.setup()
    dirs["OMT"] = dir

def add_streaming_type_spout(dirs):
    dir =  FrameBufferDirectory.create("Spout_FrameBufferDirectory", "SPOUT")
    dir.setup()
    dirs["SPOUT"] = dir


#dictionary to store the references to
db_frameHandle = {} # the draw handler 
db_drawHandle = {} # the draw handler 
db_cameraInstances = {} # the server instance

db_writeTimerHandle = {} # the write handler 
db_clientInstances = {} # the client instance

@dataclass
class FrameMetDataBuffer:
    content: str = ""

def frame_metadata(name, frame_metadata_buffer):
    def handler(scene, depsgraph):
        camera = scene.objects.get(name)
        if not camera:
            return

        container = {}
        container['version'] = 1 
        container['frame'] = scene.frame_current
        container['ts'] = 0

        extrinsic = {}
        extrinsic['pos'] = [camera.location[0], camera.location[1], camera.location[2]]
        extrinsic['quat'] = [camera.rotation_quaternion[0], camera.rotation_quaternion[1], camera.rotation_quaternion[2], camera.rotation_quaternion[3]]
        extrinsic['matrix'] = [camera.matrix_world[0][0], camera.matrix_world[0][1], camera.matrix_world[0][2], camera.matrix_world[0][3], camera.matrix_world[1][0], camera.matrix_world[1][1], camera.matrix_world[1][2], camera.matrix_world[1][3], camera.matrix_world[2][0], camera.matrix_world[2][1], camera.matrix_world[2][2], camera.matrix_world[2][3], camera.matrix_world[3][0], camera.matrix_world[3][1], camera.matrix_world[3][2], camera.matrix_world[3][3]]

        container['extrinsic'] = extrinsic

        fraMeDaPro = {}
        fraMeDaPro['freMeDaPro'] = container
        frame_metadata_buffer.content = json.dumps(fraMeDaPro)
    return handler

""" 
Obsolete function. can be removed if not needed

def write_frame(fb_client, guivars):
    global needsRedraw

    def write_frame_handler(scene, depsgraph):
        if fb_client.has_new_frame() == True:
            fb_client.apply_frame_to_image(guivars.texs_image)
            needsRedraw = True
    
    return write_frame_handler
 """
# function for the method the timer thread is calling when it is appropriate
def image_dirty_timer_call(fb_client, guivars):

    if fb_client.has_new_frame() == True:
        fb_client.apply_frame_to_image(guivars.texs_image)
        guivars.texs_image.update_tag()
    
    return guivars.refresh_rate / 1000 if guivars.enable == 1 else None


# function for the draw handler to capture the texture from the perspective of the camera
class FrameStats:
    """Per-sender timing. Averages are refreshed every `window` seconds into `snapshot`
    (read by the viewport overlay and the Performance panel)."""
    def __init__(self, name, sender_type="", window=0.5, log_interval=2.0):
        self.name = name
        self.sender_type = sender_type
        self.window = window
        self.log_interval = log_interval
        self.frames_total = 0
        self.snapshot = None
        self.last_log = time.perf_counter()
        self.reset()

    def reset(self):
        self.frames = 0
        self.totals = {}
        self.worst = 0.0
        self.t0 = time.perf_counter()

    def add(self, stage, ms):
        self.totals[stage] = self.totals.get(stage, 0.0) + ms

    def frame_done(self, frame_ms, width, height, target_fps, log=False):
        self.frames += 1
        self.frames_total += 1
        self.worst = max(self.worst, frame_ms)
        now = time.perf_counter()
        elapsed = now - self.t0
        if elapsed < self.window:
            return
        stages = {k: v / self.frames for k, v in self.totals.items()}
        self.snapshot = {
            "fps": self.frames / elapsed,
            "stages": stages,
            "total": sum(stages.values()),
            "worst": self.worst,
            "width": width,
            "height": height,
            "target_fps": target_fps,
            "frames_total": self.frames_total,
            "time": now,
        }
        if log and now - self.last_log >= self.log_interval:
            parts = " | ".join(f"{k} {v:.2f}ms" for k, v in stages.items())
            print(f"[TextureSharing] {self.name}: {self.snapshot['fps']:.1f} fps | {parts}")
            self.last_log = now
        self.reset()


db_stats = {}  # dbID -> FrameStats
db_refs = {}   # dbID -> CaptureRefs
_overlay_handle = None


def get_sender_stats(camera_name):
    for st in db_stats.values():
        if st.name == camera_name:
            return st
    return None


def _fps_color(fps, target):
    if target <= 0 or fps >= target * 0.95:
        return (0.45, 0.9, 0.45, 1.0)   # green: on target
    if fps >= target * 0.7:
        return (1.0, 0.8, 0.3, 1.0)     # orange
    return (1.0, 0.4, 0.4, 1.0)         # red


def draw_stats_overlay():
    """Viewport overlay (bottom-left) with live stats of every sender that has 'Show stats' on."""
    import blf
    context = bpy.context
    if not db_stats or context.region is None:
        return
    ui = context.preferences.system.ui_scale
    font = 0
    size = 11 * ui
    line_h = size * 1.45
    x = 12 * ui
    area = context.area
    if area is not None:  # keep clear of the toolbar
        for r in area.regions:
            if r.type == 'TOOLS' and r.width > 1:
                x += r.width
    y = 12 * ui
    blf.size(font, size)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0.0, 0.0, 0.0, 0.9)
    blf.shadow_offset(font, 1, -1)

    grey = (0.85, 0.85, 0.85, 1.0)
    white = (1.0, 1.0, 1.0, 1.0)
    lines = []  # top-down
    now = time.perf_counter()
    for dbID, st in list(db_stats.items()):
        refs = db_refs.get(dbID)
        cam = refs.camera() if refs else None
        if cam is None or not cam.TEXS_share.show_stats:
            continue
        if lines:
            lines.append(("", None))
        lines.append((f"{st.sender_type} > {st.name}", white))
        snap = st.snapshot
        if snap is None or now - snap["time"] > 2.0:
            lines.append(("idle (no frames)", (0.7, 0.7, 0.7, 1.0)))
            continue
        tgt = snap["target_fps"]
        lines.append((f"FPS          {snap['fps']:5.1f} / {tgt:.0f}", _fps_color(snap["fps"], tgt)))
        for k, v in snap["stages"].items():
            lines.append((f"{k.capitalize():<12} {v:6.2f} ms", grey))
        budget = 1000.0 / tgt if tgt > 0 else 0.0
        over = budget and snap["total"] > budget
        lines.append((f"Total        {snap['total']:6.2f} ms" + (f"  (budget {budget:.1f})" if budget else ""),
                      (1.0, 0.8, 0.3, 1.0) if over else white))
        lines.append((f"Worst        {snap['worst']:6.2f} ms", grey))
        lines.append((f"Resolution   {snap['width']} x {snap['height']}", grey))
        lines.append((f"Frames       {snap['frames_total']}", grey))

    for text, color in reversed(lines):
        if color is not None:
            blf.color(font, *color)
            blf.position(font, x, y, 0)
            blf.draw(font, text)
        y += line_h
    blf.disable(font, blf.SHADOW)


def ensure_overlay():
    global _overlay_handle
    if _overlay_handle is None:
        _overlay_handle = bpy.types.SpaceView3D.draw_handler_add(draw_stats_overlay, (), 'WINDOW', 'POST_PIXEL')


def remove_overlay():
    global _overlay_handle
    if _overlay_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_overlay_handle, 'WINDOW')
        _overlay_handle = None


def space_is_visible(context, space):
    """True if `space` belongs to an area of the screen currently shown in this window."""
    screen = context.window.screen if context.window else None
    if screen is None:
        return False
    for area in screen.areas:
        if area.type == 'VIEW_3D' and area.spaces.active == space:
            return True
    return False


def redraw_timer_call(space, fps_getter, enabled_getter):
    """Force the 3D view that drives a sender to redraw at the target fps (keeps Spout streaming
    while idle). Schedules against an absolute clock so timer lateness does not lower the fps."""
    state = {"next": time.perf_counter()}

    def tick():
        try:
            if not enabled_getter():
                return None
        except ReferenceError:  # camera data removed / file reloaded
            return None
        tagged = False
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D' and area.spaces.active == space:
                    area.tag_redraw()
                    tagged = True
        if not tagged:
            # target view not on screen: redraw the first visible 3D view instead
            for window in bpy.context.window_manager.windows:
                for area in window.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.tag_redraw()
                        break
        period = 1.0 / max(1.0, fps_getter())
        now = time.perf_counter()
        state["next"] += period
        if state["next"] < now - period:  # fell far behind (e.g. blocked UI): resync
            state["next"] = now + period
        return max(0.0, state["next"] - now)
    return tick


class CaptureRefs:
    """Blender data referenced by a sender, stored by NAME.

    Python references to ID data (Camera, Object, Scene, ...) become invalid after undo,
    file reload or deletion ("StructRNA of type Camera has been removed"), so they are
    looked up again on every frame.
    """
    def __init__(self, dbID, camera, obj, scene, layer):
        self.dbID = dbID
        self.camera_name = camera.name
        self.object_name = obj.name
        self.scene_name = scene.name
        self.layer_name = layer.name
        self.stopping = False

    def camera(self):
        return bpy.data.cameras.get(self.camera_name)

    def resolve(self):
        camera = bpy.data.cameras.get(self.camera_name)
        obj = bpy.data.objects.get(self.object_name)
        scene = bpy.data.scenes.get(self.scene_name)
        layer = scene.view_layers.get(self.layer_name) if scene else None
        if camera is None or obj is None or scene is None or layer is None:
            return None
        return camera, obj, scene, layer


def sender_target_fps(guivars, scene):
    if guivars.target_fps > 0:
        return float(guivars.target_fps)
    return scene.render.fps / scene.render.fps_base


def stop_sender(dbID):
    """Remove the draw handler and release the sender (safe to call more than once)."""
    handle = db_drawHandle.pop(dbID, None)
    if handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
    db_stats.pop(dbID, None)
    db_refs.pop(dbID, None)
    sender = db_cameraInstances.pop(dbID, None)
    if sender is not None:
        sender.release()


def texshare_capture(refs, space, offscreen, spyphonSender, frame_metadata_buffer, stats=None):
    context = bpy.context
    # The handler fires for EVERY 3D view redraw. Only render once: in the target view if it
    # is on screen, otherwise in whichever view draws first in this redraw cycle.
    if context.space_data != space and space_is_visible(context, space):
        return

    resolved = refs.resolve()
    if resolved is None:
        # camera / object / scene was deleted or renamed: stop this sender
        # (deferred, a draw handler should not remove itself while drawing)
        if not refs.stopping:
            refs.stopping = True
            print(f"[TextureSharing] '{refs.camera_name}' is gone, stopping sender.")
            dbID = refs.dbID
            bpy.app.timers.register(lambda: stop_sender(dbID), first_interval=0.0)
        return
    camera, object, scene, layer = resolved

    guivars = camera.TEXS_share
    showPreview = guivars.preview
    isFlipped = guivars.isflipped
    t_start = time.perf_counter()

    dWIDTH = guivars.capture_width
    dHEIGHT = guivars.capture_height
    applyCM = guivars.applyColorManagmentSettings

    view_matrix = object.matrix_world.inverted()

    projection_matrix = object.calc_matrix_camera(
        context.evaluated_depsgraph_get(), x=dWIDTH, y=dHEIGHT)

    offscreen.draw_view3d(
        scene,
        layer,
        space,
        context.region,
        view_matrix,
        projection_matrix,
        do_color_management=applyCM,
        draw_background=not guivars.backgroundTransparent)
    t_render = time.perf_counter()

    if showPreview:
        gpu.state.depth_test_set("NONE")
        spyphonSender.draw_texture(offscreen, (10, 10), dWIDTH / 4, dHEIGHT / 4)

    #if spyphonSender.can_memory_buffer() == True:
    #    spyphonSender.write_memory_buffer(camera.name, buffer, len(buffer))

    spyphonSender.send_texture(offscreen, dWIDTH, dHEIGHT, isFlipped)

    if stats is not None:
        t_end = time.perf_counter()
        stats.add("render", (t_render - t_start) * 1000.0)
        for stage, ms in getattr(spyphonSender, "last_timings", {}).items():
            stats.add(stage, ms)
        stats.frame_done((t_end - t_start) * 1000.0, dWIDTH, dHEIGHT,
                         sender_target_fps(guivars, scene), log=guivars.log_stats)

          
# main function called when the settings 'enable' property is changed
def texshare_send(self, context):
    global db_drawHandle
    global db_cameraInstances
    
    guivars = context.camera.TEXS_share
    
    # my database ID
    dbID = guivars.dbID
    
    # if streaming has been enabled and no id has yet been stored in the db
    if guivars.enable == 1 and dbID not in db_drawHandle:
        # first we create a unique identifier for the reference db dicts
        dbID = str(uuid.uuid1())
        updateDraw = False
        
        dWIDTH = guivars.capture_width
        dHEIGHT = guivars.capture_height
        
        # create a new spout sender instance
        fbSender = FrameBufferSharingServer.create(context.camera.name, guivars.streaming_type, guivars.steady_stream)
        fbSender.setup()

        #if spyphonSender.can_memory_buffer() == True:
        ##    spyphonSender.create_memory_buffer(context.camera.name, 1024)

        # create a off screen renderer
        offscreen = gpu.types.GPUOffScreen(dWIDTH, dHEIGHT)

        mySpace = context.space_data
        myRegion = context.region
 
        for area in bpy.data.workspaces[guivars.workspace].screens[0].areas:
            if area.type == 'VIEW_3D':
                myRegion = area.regions[0]
                for spaces in area.spaces:
                    if spaces.type == 'VIEW_3D':
                        mySpace = spaces

        myScene = bpy.data.scenes[guivars.scene]
        myLayer = myScene.view_layers[guivars.layer]

        myCurrentScene = bpy.context.window.scene
        myCurrentLayer = bpy.context.window.view_layer

        # quickly open the to be rendered scene and layer to avoid a crash of blender
        bpy.context.window.scene = myScene
        bpy.context.window.view_layer = myLayer

        bpy.context.window.scene = myCurrentScene
        bpy.context.window.view_layer = myCurrentLayer

        frame_metadata_buffer = FrameMetDataBuffer("test")

        # collect all the arguments to pass to the draw handler
        refs = CaptureRefs(dbID, context.camera, context.object, myScene, myLayer)
        stats = FrameStats(context.camera.name, guivars.streaming_type)
        db_stats[dbID] = stats
        db_refs[dbID] = refs
        ensure_overlay()
        args = (refs, mySpace, offscreen, fbSender, frame_metadata_buffer, stats)
        
        # frameHandler = frame_metadata(context.camera.name, frame_metadata_buffer)
        # bpy.app.handlers.depsgraph_update_post.append(frameHandler)

        # instantiate the draw handler, 
        # using the texshare_capture function defined above
        drawhandle = bpy.types.SpaceView3D.draw_handler_add(texshare_capture, args, 'WINDOW', 'POST_PIXEL')
        
        # store the references inside the db-dicts
        #db_frameHandle[dbID] = frameHandler
        db_drawHandle[dbID] = drawhandle
        db_cameraInstances[dbID] = fbSender

        # Spout has no steady-stream thread: keep the target view redrawing at scene fps
        if guivars.streaming_type == 'SPOUT':
            def scene_fps(r=refs):
                scn = bpy.data.scenes.get(r.scene_name)
                cam = r.camera()
                if scn is None or cam is None:
                    return 30.0
                return sender_target_fps(cam.TEXS_share, scn)
            def still_enabled(r=refs):
                cam = r.camera()
                return r.dbID in db_drawHandle and cam is not None and cam.TEXS_share.enable
            tick = redraw_timer_call(mySpace, scene_fps, still_enabled)
            bpy.app.timers.register(tick)
        
    # if streaming has been disabled and my ID is still stored in the db
    if guivars.enable == 0 and dbID in db_drawHandle:
        #bpy.app.handlers.depsgraph_update_post.remove(db_frameHandle[dbID])
        stop_sender(dbID)
        dbID == "off"
    
    # store the database ID again inside the settings
    guivars.dbID = dbID

          
# main function called when the share receive 'enable' property is changed
def texshare_receive(self, context):
    global db_writeTimerHandle
    global db_clientInstances
    
    guivars = self
    
    # my database ID
    dbID = guivars.dbID
  
    # if streaming has been enabled and no id has yet been stored in the db
    if guivars.enable == 1 and dbID not in db_writeTimerHandle:
        # first we create a unique identifier for the reference db dicts
        dbID = str(uuid.uuid1())

        server = guivars.texs_server

        stream_type = guivars.streaming_type
        
        # create a new spout sender instance
        fb_client = FrameBufferSharingClient.create(server, stream_type)
        fb_client.setup(fb_directories.get(stream_type).get_servers())

        """ 
        Obsolete lines. can be removed in future

        create a off screen renderer
        offscreen = gpu.types.GPUOffScreen(dWIDTH, dHEIGHT)

        collect all the arguments to pass to the write handler
        write_handler = None
        following code is not needed anymore and replace by a simple timer down below
        write_handler = write_frame(fb_client, guivars)
        bpy.app.handlers.depsgraph_update_pre.append(write_handler)
        """        

        # register the method to dirty the image
        timer_call = functools.partial(fb_client.timer_call, guivars)
        bpy.app.timers.register(timer_call)

        # store the references inside the db-dicts
        #db_frameHandle[dbID] = frameHandler
        db_writeTimerHandle[dbID] = timer_call
        db_clientInstances[dbID] = fb_client

    # if streaming has been disabled and my ID is still stored in the db
    if guivars.enable == 0 and dbID in db_writeTimerHandle:
        bpy.app.timers.unregister(db_writeTimerHandle[dbID])
        db_clientInstances[dbID].release()
        #removing my ID
        db_writeTimerHandle.pop(dbID, None)
        db_clientInstances.pop(dbID, None)
        dbID == "off"


    # store the database ID again inside the settings
    guivars.dbID = dbID


class TEXS_OT_ItemCreate(bpy.types.Operator):
    """Create new texture receiver"""
    bl_idname = "textureshare.createitem"
    bl_label = "Create"

    type : bpy.props.StringProperty()
    server: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        keys = bpy.context.scene.TEXS_imgs
        new_item = keys.add()
        # we assume the new key is added at the end of the collection, so we get the index by:
        index = len(bpy.context.scene.TEXS_imgs.keys()) -1 
        new_item.streaming_type = self.type
        if self.type == 'SPOUT':
            new_item.name = "SpoutReceiver"
        if self.type == 'NDI':
            new_item.name = "NDIReceiver"
        if self.type == 'OMT':
            new_item.name = "OMTReceiver"
        new_item.texs_server = self.server

        return {'RUNNING_MODAL'}


#######################################
#  Delete TEXS Settings               #
#######################################

class TEXS_OT_ItemDelete(bpy.types.Operator):
    """Delete this texture receiver"""
    bl_idname = "textureshare.deleteitem"
    bl_label = "Delete"

    index : bpy.props.IntProperty(default=0)

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        bpy.context.scene.TEXS_imgs.remove(self.index)
        return {'RUNNING_MODAL'}

#######################################
#  UPDATE TEXS DIRECTORY              #
#######################################

class TEXS_OT_DirUpdate(bpy.types.Operator):
    """update frame share directory"""
    bl_idname = "textureshare.directoryupdate"
    bl_label = "Update"

    global fb_directories
    type : bpy.props.StringProperty() 

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        for key, value in fb_directories.items():
            if self.type == key:
                value.update()
        return {'RUNNING_MODAL'}

#######################################
#  LIVE MODE PRESET                   #
#######################################

LIVE_BACKUP_KEY = "texs_live_mode_backup"

# (data path relative to the scene, live value)
LIVE_MODE_SETTINGS = (
    ("render.use_simplify", True),
    ("render.simplify_subdivision", 1),
    ("render.simplify_child_particles", 0.2),
    ("render.simplify_volumes", 0.25),
    ("render.use_motion_blur", False),
    ("eevee.taa_samples", 4),
    ("eevee.use_raytracing", False),
    ("eevee.use_shadow_jitter_viewport", False),
    ("eevee.shadow_resolution_scale", 0.5),
    ("eevee.shadow_ray_count", 1),
    ("eevee.shadow_step_count", 2),
    ("eevee.use_volumetric_shadows", False),
    ("eevee.volumetric_tile_size", '16'),
    ("eevee.volumetric_samples", 32),
    ("sync_mode", 'FRAME_DROP'),
)


def _resolve_path(scene, path):
    owner = scene
    parts = path.split(".")
    for part in parts[:-1]:
        owner = getattr(owner, part)
    return owner, parts[-1]


def live_mode_active(scene):
    return scene is not None and LIVE_BACKUP_KEY in scene


class TEXS_OT_LiveMode(bpy.types.Operator):
    """Toggle a lightweight EEVEE / playback preset for realtime streaming. Original settings are stored in the scene and restored when switched off"""
    bl_idname = "textureshare.livemode"
    bl_label = "Live Mode"
    bl_options = {'REGISTER', 'UNDO'}

    scene_name: bpy.props.StringProperty()

    def execute(self, context):
        scene = bpy.data.scenes.get(self.scene_name) or context.scene

        if live_mode_active(scene):
            backup = json.loads(scene[LIVE_BACKUP_KEY])
            for path, value in backup.items():
                try:
                    owner, attr = _resolve_path(scene, path)
                    setattr(owner, attr, value)
                except (AttributeError, TypeError, ValueError) as ex:
                    print(f"[TextureSharing] Live mode restore skipped {path}: {ex}")
            del scene[LIVE_BACKUP_KEY]
            self.report({'INFO'}, f"Live mode OFF: settings of '{scene.name}' restored")
        else:
            backup = {}
            for path, value in LIVE_MODE_SETTINGS:
                try:
                    owner, attr = _resolve_path(scene, path)
                    backup[path] = getattr(owner, attr)
                    setattr(owner, attr, value)
                except (AttributeError, TypeError, ValueError) as ex:
                    print(f"[TextureSharing] Live mode skipped {path}: {ex}")
            scene[LIVE_BACKUP_KEY] = json.dumps(backup)
            self.report({'INFO'}, f"Live mode ON for '{scene.name}'")

        for window in context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        return {'FINISHED'}


op_classes = (
    TEXS_OT_ItemCreate,
    TEXS_OT_ItemDelete,
    TEXS_OT_DirUpdate,
    TEXS_OT_LiveMode,
)

def register():
    for cls in op_classes:
        bpy.utils.register_class(cls)

    for key, value in fb_directories.items():
        value.register()

def unregister():
    for dbID in list(db_drawHandle.keys()):
        stop_sender(dbID)
    remove_overlay()
    for cls in reversed(op_classes):
        bpy.utils.unregister_class(cls)

    for key, value in fb_directories.items():
        value.unregister()
