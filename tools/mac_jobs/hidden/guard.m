// Loaded into a program by hidden.py. Stops, and writes to $HIDDEN_LOG, each way the program could reach the user: a window or panel
// shown, the focus or a Dock icon taken, the pointer moved, hidden or captured, sound started. The program draws as ever.
#import <AppKit/AppKit.h>
#import <AudioToolbox/AudioToolbox.h>
#import <CoreAudio/CoreAudio.h>
#import <objc/runtime.h>

static void say(const char *what) {
  const char *path = getenv("HIDDEN_LOG");
  FILE *log = path ? fopen(path, "a") : NULL;
  if (log) {
    fprintf(log, "%s\n", what);
    fclose(log);
  }
}

static void sayMethod(SEL method) {
  say([NSString stringWithFormat:@"stopped %s", sel_getName(method)].UTF8String);
}

static void with(id self, SEL method, id argument) { sayMethod(method); }
static void without(id self, SEL method) { sayMethod(method); }
static void withBool(id self, SEL method, BOOL argument) { sayMethod(method); }
static void withNumber(id self, SEL method, NSUInteger argument) { sayMethod(method); }
static BOOL policy(id self, SEL method, NSInteger wanted) {
  sayMethod(method);
  return YES;
}
static NSInteger attention(id self, SEL method, NSUInteger kind) {
  sayMethod(method);
  return 0;
}
static NSModalResponse modal(id self, SEL method) {
  sayMethod(method);
  return NSModalResponseCancel;
}
static void order(id self, SEL method, NSWindowOrderingMode mode, NSInteger other) {
  if (mode != NSWindowOut) {
    sayMethod(method);
  }
}
static void visible(id self, SEL method, BOOL shown) {
  if (shown) {
    sayMethod(method);
  }
}

static void replace(Class owner, SEL method, IMP with) {
  Method found = class_getInstanceMethod(owner, method);
  if (found && !class_addMethod(owner, method, with, method_getTypeEncoding(found))) {
    method_setImplementation(found, with);
  }
}

static OSStatus unitStart(AudioUnit unit) {
  say("stopped sound");
  return noErr;
}
static OSStatus deviceStart(AudioObjectID device, AudioDeviceIOProcID process) {
  say("stopped sound");
  return noErr;
}
static OSStatus queueStart(AudioQueueRef queue, const AudioTimeStamp *at) {
  say("stopped sound");
  return noErr;
}
static void beep(void) { say("stopped sound"); }
static CGError associate(boolean_t connected) {
  say("stopped the pointer's capture");
  return kCGErrorSuccess;
}
static CGError warp(CGPoint to) {
  say("stopped the pointer's move");
  return kCGErrorSuccess;
}
static CGError warpOn(CGDirectDisplayID display, CGPoint to) { return warp(to); }
static CGError hidePointer(CGDirectDisplayID display) {
  say("stopped the pointer's hiding");
  return kCGErrorSuccess;
}
static CGError capture(CGDirectDisplayID display) {
  say("stopped the display's capture");
  return kCGErrorFailure;
}
static void post(CGEventTapLocation tap, CGEventRef event) { say("stopped a made key or click"); }
static OSStatus transform(const ProcessSerialNumber *process, ProcessApplicationTransformState state) {
  say("stopped TransformProcessType");
  return noErr;
}

#define INSTEAD(ours, theirs)                                                                                                  \
  __attribute__((used, section("__DATA,__interpose"))) static const struct {                                                   \
    const void *with, *of;                                                                                                     \
  } instead_##theirs = {(const void *)ours, (const void *)theirs}
INSTEAD(unitStart, AudioOutputUnitStart);
INSTEAD(deviceStart, AudioDeviceStart);
INSTEAD(queueStart, AudioQueueStart);
INSTEAD(beep, NSBeep);
INSTEAD(associate, CGAssociateMouseAndMouseCursorPosition);
INSTEAD(warp, CGWarpMouseCursorPosition);
INSTEAD(warpOn, CGDisplayMoveCursorToPoint);
INSTEAD(hidePointer, CGDisplayHideCursor);
INSTEAD(capture, CGDisplayCapture);
INSTEAD(post, CGEventPost);
INSTEAD(transform, TransformProcessType);

__attribute__((constructor)) static void start(void) {
  Class window = NSWindow.class, app = NSApplication.class;
  replace(window, @selector(makeKeyAndOrderFront:), (IMP)with);
  replace(window, @selector(orderFront:), (IMP)with);
  replace(window, @selector(orderBack:), (IMP)with);
  replace(window, @selector(orderFrontRegardless), (IMP)without);
  replace(window, @selector(orderWindow:relativeTo:), (IMP)order);
  replace(window, @selector(setIsVisible:), (IMP)visible);
  replace(window, @selector(toggleFullScreen:), (IMP)with);
  replace(app, @selector(activateIgnoringOtherApps:), (IMP)withBool);
  replace(app, @selector(activate), (IMP)without);
  replace(app, @selector(setActivationPolicy:), (IMP)policy);
  replace(app, @selector(setPresentationOptions:), (IMP)withNumber);
  replace(app, @selector(requestUserAttention:), (IMP)attention);
  replace(NSAlert.class, @selector(runModal), (IMP)modal);
  replace(NSSavePanel.class, @selector(runModal), (IMP)modal);
  replace(NSOpenPanel.class, @selector(runModal), (IMP)modal);
  method_setImplementation(class_getClassMethod(NSCursor.class, @selector(hide)), (IMP)without);
  say("guarded");
}
