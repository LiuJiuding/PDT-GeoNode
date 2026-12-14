/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include <algorithm>
#include <bit>
#include <cmath>
#include <numeric>

#include "BLI_array.hh"
#include "BLI_color.hh"
#include "BLI_math_quaternion_types.hh"
#include "BLI_math_vector_types.hh"
#include "BLI_sort.hh"
#include "BLI_string.hh"
#include "BLI_string_utf8.hh"

#include "BKE_instances.hh"

#include "DNA_meshdata_types.h"
#include "DNA_space_types.h"

#include "spreadsheet_column_values.hh"
#include "spreadsheet_sort.hh"

namespace blender::ed::spreadsheet {

int spreadsheet_component_count(const eSpreadsheetColumnValueType type)
{
  switch (type) {
    case SPREADSHEET_VALUE_TYPE_FLOAT2:
    case SPREADSHEET_VALUE_TYPE_INT32_2D:
      return 2;
    case SPREADSHEET_VALUE_TYPE_FLOAT3:
    case SPREADSHEET_VALUE_TYPE_INT32_3D:
      return 3;
    case SPREADSHEET_VALUE_TYPE_FLOAT4:
    case SPREADSHEET_VALUE_TYPE_COLOR:
    case SPREADSHEET_VALUE_TYPE_BYTE_COLOR:
    case SPREADSHEET_VALUE_TYPE_QUATERNION:
      return 4;
    case SPREADSHEET_VALUE_TYPE_BOOL:
    case SPREADSHEET_VALUE_TYPE_INT8:
    case SPREADSHEET_VALUE_TYPE_INT32:
    case SPREADSHEET_VALUE_TYPE_INT64:
    case SPREADSHEET_VALUE_TYPE_FLOAT:
    case SPREADSHEET_VALUE_TYPE_INSTANCES:
    case SPREADSHEET_VALUE_TYPE_STRING:
    case SPREADSHEET_VALUE_TYPE_FLOAT4X4:
    case SPREADSHEET_VALUE_TYPE_BUNDLE_ITEM:
    case SPREADSHEET_VALUE_TYPE_UNKNOWN:
      break;
  }
  return 1;
}

StringRefNull spreadsheet_component_name(const eSpreadsheetColumnValueType type,
                                         const int component)
{
  static const StringRefNull numeric_names[4] = {"X", "Y", "Z", "W"};
  static const StringRefNull color_names[4] = {"R", "G", "B", "A"};
  if (spreadsheet_component_count(type) <= 1) {
    return "";
  }
  const int index = std::clamp(component, 0, 3);
  if (ELEM(type, SPREADSHEET_VALUE_TYPE_COLOR, SPREADSHEET_VALUE_TYPE_BYTE_COLOR)) {
    return color_names[index];
  }
  return numeric_names[index];
}

bool spreadsheet_sort_is_active(const SpreadsheetTable &table)
{
  return table.sort_column_name[0] != '\0' &&
         table.sort_direction != SPREADSHEET_SORT_NONE;
}

bool spreadsheet_column_type_is_sortable(const eSpreadsheetColumnValueType type)
{
  return !ELEM(type,
               SPREADSHEET_VALUE_TYPE_FLOAT4X4,
               SPREADSHEET_VALUE_TYPE_BUNDLE_ITEM,
               SPREADSHEET_VALUE_TYPE_UNKNOWN);
}

eSpreadsheetSortDirection spreadsheet_sort_next_direction(const eSpreadsheetSortDirection direction)
{
  switch (direction) {
    case SPREADSHEET_SORT_NONE:
      return SPREADSHEET_SORT_ASCENDING;
    case SPREADSHEET_SORT_ASCENDING:
      return SPREADSHEET_SORT_DESCENDING;
    case SPREADSHEET_SORT_DESCENDING:
      return SPREADSHEET_SORT_NONE;
  }
  return SPREADSHEET_SORT_NONE;
}

void spreadsheet_sort_clear(SpreadsheetTable &table)
{
  table.sort_column_name[0] = '\0';
  table.sort_direction = SPREADSHEET_SORT_NONE;
  table.sort_component = 0;
}

void spreadsheet_sort_set(SpreadsheetTable &table,
                          const StringRef column_name,
                          const eSpreadsheetSortDirection direction,
                          const int component)
{
  if (column_name.is_empty() || direction == SPREADSHEET_SORT_NONE) {
    spreadsheet_sort_clear(table);
    return;
  }
  BLI_strncpy_utf8(table.sort_column_name, column_name.data(), sizeof(table.sort_column_name));
  table.sort_direction = direction;
  table.sort_component = int8_t(std::clamp(component, 0, 3));
}

/* -------------------------------------------------------------------- */
/** \name Sort keys
 * \{ */

/**
 * Total order for floats: `-0` and `+0` are equal, NaN sorts after every number in *both*
 * directions (the direction only reverses the comparison of the keys, never the NaN rule).
 */
struct FloatSortKey {
  uint32_t bits = 0;
  bool is_nan = false;

  bool operator<(const FloatSortKey &other) const
  {
    return bits < other.bits;
  }
};

/** NaN handling lives outside `operator<`, because reversing the comparison must not move NaNs. */
template<typename Key> static bool sort_key_is_nan(const Key & /*key*/)
{
  return false;
}

static bool sort_key_is_nan(const FloatSortKey &key)
{
  return key.is_nan;
}

static FloatSortKey float_sort_key(const float value)
{
  if (std::isnan(value)) {
    return {0, true};
  }
  float normalized = value;
  if (normalized == 0.0f) {
    normalized = 0.0f;
  }
  const uint32_t bits = std::bit_cast<uint32_t>(normalized);
  return {(bits & 0x80000000u) ? ~bits : (bits | 0x80000000u), false};
}

static float component_value(const float2 value, const int component)
{
  return component == 1 ? value.y : value.x;
}

static float component_value(const float3 value, const int component)
{
  return component == 0 ? value.x : (component == 1 ? value.y : value.z);
}

static float component_value(const float4 value, const int component)
{
  return component == 0 ? value.x :
         component == 1 ? value.y :
         component == 2 ? value.z :
                         value.w;
}

static float component_value(const math::Quaternion value, const int component)
{
  return component == 0 ? value.x :
         component == 1 ? value.y :
         component == 2 ? value.z :
                         value.w;
}

static int64_t component_value(const int2 value, const int component)
{
  return component == 1 ? value.y : value.x;
}

static int64_t component_value(const short2 value, const int component)
{
  return component == 1 ? int64_t(value.y) : int64_t(value.x);
}

static int64_t component_value(const int3 value, const int component)
{
  return component == 0 ? value.x : (component == 1 ? value.y : value.z);
}

/** Stable sort of `rows` by `key_fn(data[row])`. Returns the real row indices in display order. */
template<typename Key, typename T, typename KeyFn>
static Vector<int> sort_rows_by_key(const VArray<T> &data,
                                    const IndexMask &rows,
                                    const bool descending,
                                    KeyFn key_fn)
{
  const int rows_num = int(rows.size());
  Array<Key> keys(rows_num);
  for (const int i : IndexRange(rows_num)) {
    keys[i] = key_fn(data[rows[i]]);
  }
  Array<int> order(rows_num);
  std::iota(order.begin(), order.end(), 0);
  /* Equal keys fall back to the local index, which makes the order stable without `stable_sort`
   * (that keeps it deterministic and lets the parallel sort be used). */
  const auto key_less = [&](const int a, const int b) {
    const bool a_is_nan = sort_key_is_nan(keys[a]);
    const bool b_is_nan = sort_key_is_nan(keys[b]);
    if (a_is_nan != b_is_nan) {
      /* NaNs are last in both directions. */
      return !a_is_nan;
    }
    return descending ? keys[b] < keys[a] : keys[a] < keys[b];
  };
  parallel_sort(order.begin(), order.end(), [&](const int a, const int b) {
    if (key_less(a, b)) {
      return true;
    }
    if (key_less(b, a)) {
      return false;
    }
    return a < b;
  });
  Vector<int> result(rows_num);
  for (const int i : IndexRange(rows_num)) {
    result[i] = int(rows[order[i]]);
  }
  return result;
}

/** \} */

Vector<int> spreadsheet_sort_rows(const ColumnValues &values,
                                 const IndexMask &visible_rows,
                                 const eSpreadsheetSortDirection direction,
                                 const int component)
{
  if (direction == SPREADSHEET_SORT_NONE) {
    return {};
  }
  const GVArray &data = values.data();
  const int64_t data_size = values.size();
  if (data_size == 0) {
    return {};
  }
  /* Defensive: a column that does not cover the visible rows is not sorted at all. */
  const int64_t rows_num = visible_rows.size();
  for (const int64_t i : IndexRange(rows_num)) {
    const int64_t row = visible_rows[i];
    if (row < 0 || row >= data_size) {
      return {};
    }
  }

  const bool descending = direction == SPREADSHEET_SORT_DESCENDING;
  const int component_count = spreadsheet_component_count(values.type());
  const int comp = std::clamp(component, 0, component_count - 1);
  const CPPType &type = data.type();

  if (type.is<bool>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<bool>(), visible_rows, descending, [](const bool value) {
          return int64_t(value);
        });
  }
  if (type.is<int8_t>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<int8_t>(), visible_rows, descending, [](const int8_t value) {
          return int64_t(value);
        });
  }
  if (type.is<int>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<int>(), visible_rows, descending, [](const int value) {
          return int64_t(value);
        });
  }
  if (type.is<int64_t>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<int64_t>(), visible_rows, descending, [](const int64_t value) {
          return value;
        });
  }
  if (type.is<short2>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<short2>(), visible_rows, descending, [comp](const short2 value) {
          return component_value(value, comp);
        });
  }
  if (type.is<int2>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<int2>(), visible_rows, descending, [comp](const int2 value) {
          return component_value(value, comp);
        });
  }
  if (type.is<int3>()) {
    return sort_rows_by_key<int64_t>(
        data.typed<int3>(), visible_rows, descending, [comp](const int3 value) {
          return component_value(value, comp);
        });
  }
  if (type.is<float>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<float>(), visible_rows, descending, [](const float value) {
          return float_sort_key(value);
        });
  }
  if (type.is<float2>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<float2>(), visible_rows, descending, [comp](const float2 value) {
          return float_sort_key(component_value(value, comp));
        });
  }
  if (type.is<float3>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<float3>(), visible_rows, descending, [comp](const float3 value) {
          return float_sort_key(component_value(value, comp));
        });
  }
  if (type.is<float4>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<float4>(), visible_rows, descending, [comp](const float4 value) {
          return float_sort_key(component_value(value, comp));
        });
  }
  if (type.is<math::Quaternion>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<math::Quaternion>(), visible_rows, descending,
        [comp](const math::Quaternion value) {
          return float_sort_key(component_value(value, comp));
        });
  }
  if (type.is<ColorGeometry4f>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<ColorGeometry4f>(), visible_rows, descending,
        [comp](const ColorGeometry4f value) {
          return float_sort_key(component_value(float4(value), comp));
        });
  }
  if (type.is<ColorGeometry4b>()) {
    return sort_rows_by_key<FloatSortKey>(
        data.typed<ColorGeometry4b>(), visible_rows, descending,
        [comp](const ColorGeometry4b value) {
          return float_sort_key(component_value(float4(color::decode(value)), comp));
        });
  }
  if (type.is<std::string>()) {
    return sort_rows_by_key<std::string>(
        data.typed<std::string>(), visible_rows, descending, [](const std::string &value) {
          return value;
        });
  }
  if (type.is<MStringProperty>()) {
    return sort_rows_by_key<std::string>(
        data.typed<MStringProperty>(), visible_rows, descending,
        [](const MStringProperty value) {
          return std::string(StringRef(value.s, value.s_len));
        });
  }
  if (type.is<bke::InstanceReference>()) {
    return sort_rows_by_key<std::string>(
        data.typed<bke::InstanceReference>(), visible_rows, descending,
        [](const bke::InstanceReference value) {
          const StringRef name = value.name();
          return name.is_empty() ? std::string("(Geometry)") : std::string(name);
        });
  }

  /* Matrix, bundle items and unknown types have no meaningful order. */
  return {};
}

}  // namespace blender::ed::spreadsheet
