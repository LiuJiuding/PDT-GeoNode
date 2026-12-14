/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include "DNA_node_types.h"

#include "NOD_socket_items.hh"

namespace blender::nodes {

/**
 * PDT fork: the **channel list** of the `PDT Python SOP` node (`tools/pdt/spec/pdt_python.md`).
 *
 * A channel is a named value socket the user adds to the node (a per-node spare parameter, in
 * Houdini terms); the script reads it with `channels["name"]`. This is the same shape as
 * #PDTWrangleItemsAccessor: one socket per item, the item carries only the name and the socket
 * type, and the shared `socket_items::` helpers provide the add/remove/move operators, the list
 * panel, the unique naming and the blend read/write.
 */
struct PDTPythonItemsAccessor : public socket_items::SocketItemsAccessorDefaults {
  using ItemT = NodeGeometryPDTPythonItem;
  static StructRNA **item_srna;
  static int node_type;
  static constexpr StringRefNull node_idname = "GeometryNodePDTPython";
  static constexpr bool has_type = true;
  static constexpr bool has_name = true;
  struct operator_idnames {
    static constexpr StringRefNull add_item = "NODE_OT_pdt_python_channel_add";
    static constexpr StringRefNull remove_item = "NODE_OT_pdt_python_channel_remove";
    static constexpr StringRefNull move_item = "NODE_OT_pdt_python_channel_move";
  };
  struct ui_idnames {
    static constexpr StringRefNull list = "NODE_UL_pdt_python_channels";
  };
  struct rna_names {
    static constexpr StringRefNull items = "channels";
    static constexpr StringRefNull active_index = "active_index";
  };

  static socket_items::SocketItemsRef<NodeGeometryPDTPythonItem> get_items_from_node(bNode &node)
  {
    auto *storage = static_cast<NodeGeometryPDTPython *>(node.storage);
    return {&storage->items, &storage->items_num, &storage->active_index};
  }

  static void copy_item(const NodeGeometryPDTPythonItem &src, NodeGeometryPDTPythonItem &dst)
  {
    dst = src;
    dst.name = BLI_strdup_null(dst.name);
  }

  static void destruct_item(NodeGeometryPDTPythonItem *item)
  {
    MEM_SAFE_DELETE(item->name);
  }

  static void blend_write_item(BlendWriter *writer, const ItemT &item);
  static void blend_read_data_item(BlendDataReader *reader, ItemT &item);

  static eNodeSocketDatatype get_socket_type(const NodeGeometryPDTPythonItem &item)
  {
    return item.socket_type;
  }

  static char **get_name(NodeGeometryPDTPythonItem &item)
  {
    return &item.name;
  }

  /** The four value types the Python API maps directly: float, int, vector, string. */
  static bool supports_socket_type(const eNodeSocketDatatype socket_type,
                                   const int /*ntree_type*/)
  {
    return socket_type == SOCK_FLOAT || socket_type == SOCK_INT || socket_type == SOCK_VECTOR ||
           socket_type == SOCK_STRING;
  }

  static void init_with_socket_type_and_name(bNode &node,
                                             NodeGeometryPDTPythonItem &item,
                                             const eNodeSocketDatatype socket_type,
                                             const char *name)
  {
    auto *storage = static_cast<NodeGeometryPDTPython *>(node.storage);
    item.socket_type = socket_type;
    item.identifier = storage->next_identifier++;
    socket_items::set_item_name_and_make_unique<PDTPythonItemsAccessor>(node, item, name);
  }

  static std::string socket_identifier_for_item(const NodeGeometryPDTPythonItem &item)
  {
    return "Channel_" + std::to_string(item.identifier);
  }
};

}  // namespace blender::nodes
