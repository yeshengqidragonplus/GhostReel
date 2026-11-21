// Entry point of the AlphaClip GDExtension: registers the classes and the `.webm` loader with the engine.
#include <gdextension_interface.h>

#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/defs.hpp>
#include <godot_cpp/godot.hpp>

#include "alphaclip_playback.h"
#include "alphaclip_stream.h"
#include "alphaclip_texture.h"

using namespace godot;
using namespace alphaclip_godot;

namespace {

// A plain pointer on purpose: no object of a Godot type may exist at file level (see alphaclip_texture.cpp).
Ref<AlphaClipStreamLoader>* g_loader = nullptr;

void initialize(ModuleInitializationLevel p_level) {
  if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
    return;
  }
  GDREGISTER_CLASS(AlphaClipTexture);
  GDREGISTER_CLASS(AlphaClipStreamPlayback);
  GDREGISTER_CLASS(AlphaClipStream);
  GDREGISTER_CLASS(AlphaClipStreamLoader);
  g_loader = new Ref<AlphaClipStreamLoader>();
  g_loader->instantiate();
  ResourceLoader::get_singleton()->add_resource_format_loader(*g_loader);
}

void terminate(ModuleInitializationLevel p_level) {
  if (p_level != MODULE_INITIALIZATION_LEVEL_SCENE) {
    return;
  }
  if (g_loader != nullptr) {
    ResourceLoader::get_singleton()->remove_resource_format_loader(*g_loader);
    delete g_loader;
    g_loader = nullptr;
  }
  AlphaClipTexture::free_shared();
}

}  // namespace

extern "C" {

GDExtensionBool GDE_EXPORT alphaclip_godot_init(GDExtensionInterfaceGetProcAddress p_get_proc_address,
                                                GDExtensionClassLibraryPtr p_library,
                                                GDExtensionInitialization* r_initialization) {
  GDExtensionBinding::InitObject init_obj(p_get_proc_address, p_library, r_initialization);
  init_obj.register_initializer(initialize);
  init_obj.register_terminator(terminate);
  init_obj.set_minimum_library_initialization_level(MODULE_INITIALIZATION_LEVEL_SCENE);
  return init_obj.init();
}

}  // extern "C"
