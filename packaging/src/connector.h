// Starts Contents/Helpers/wblood-connector for the first window of an ordinary launch. The worker is
// the only part of the app with network access.
#pragma once
#include <stdbool.h>

// FD:PID of the window's end. desktop/connector_io.c reads it.
#define CONNECTOR_ENV "WBLOOD_UI_LINK"

// False for anything but a plain launch on the default socket. An unknown WBLOOD_ setting means a
// test or a script, so it also gets no worker.
bool connector_wanted(int argc, char *const environment[], const char *default_socket);
// Call before going offline. Returns the window's end, or -1 with wblood_error set.
int connector_start(const char *program, const char *home);
// Lets the descriptor and its name survive the exec that follows.
bool connector_hand_over(int fd);
