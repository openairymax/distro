/*
 * SPDX-License-Identifier: LGPL-2.1-or-later
 * 回归用例：已销毁但仍被持有的窗口不得让 similar image surface 构造崩溃。
 */
#include <gdk/gdk.h>

static GdkWindow *
make_window (void)
{
  GdkWindowAttr attr = { 0, };
  GdkScreen *screen = gdk_screen_get_default ();

  attr.window_type = GDK_WINDOW_TOPLEVEL;
  attr.width = 32;
  attr.height = 32;
  attr.wclass = GDK_INPUT_OUTPUT;
  attr.event_mask = GDK_EXPOSURE_MASK;
  attr.title = "gtk3-gone-window";

  return gdk_window_new (gdk_screen_get_root_window (screen),
                         &attr, GDK_WA_TITLE);
}

int
main (int argc, char **argv)
{
  GdkWindow *window;
  cairo_surface_t *surface;

  gdk_init (&argc, &argv);
  window = make_window ();
  g_assert_nonnull (window);

  g_object_ref (window);
  gdk_window_destroy (window);

  surface = gdk_window_create_similar_image_surface (window,
                                                     CAIRO_FORMAT_ARGB32,
                                                     16, 16, 1);
  g_assert_nonnull (surface);
  g_assert_cmpint (cairo_surface_status (surface), ==, CAIRO_STATUS_SUCCESS);
  g_assert_cmpint (cairo_image_surface_get_width (surface), ==, 16);
  g_assert_cmpint (cairo_image_surface_get_height (surface), ==, 16);

  cairo_surface_destroy (surface);
  g_object_unref (window);
  return 0;
}
