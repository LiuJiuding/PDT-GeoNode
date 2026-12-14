/* SPDX-FileCopyrightText: 2026 Liu Jiuding
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup nodes
 *
 * `28-执行后端迁移评估.md` 路线 B：把 `pdt_wrangle::Program` 的字节码用 LLVM ORC 编成机器码。
 *
 * 这一层只替换 **执行器**：`Program` 仍是前端（词法/语法/类型检查/字节码）的产物，
 * host 的属性绑定、`parallel_for`、拓扑、通道与曲线全都不变——JIT 拿到的就是同一份
 * 寄存器文件（`Frame::s` / `v` / `q` / `m`）。所以两套后端的语义必须逐条一致：
 * 每个 `case` 都照 `pdt_wrangle_vm.hh` 的 `run()` 写，测法见文件末尾。
 *
 * **只编"纯寄存器"程序**：读写显式索引（`fpoint`）、缓冲写（`setpointattrib`）、拓扑
 * （`addpoint`…）与 `chramp` 都要回调 host，那些程序一律留在 VM（`eligible()`）。这也是
 * 分层触发的第二半：元素数低于 `element_threshold()` 时也走 VM，编译延迟不值得。
 *
 * **安全**：把"每条指令都数一遍预算"换成"只数**回边**"——前向跳转不可能构成死循环，
 * 回边按 `i - target + 1` 计步，超过 `budget` 就返回 `RunStatus::BudgetExceeded`，
 * 与 VM 的 `default_step_budget` 是同一个语义（`bounded-execution`）。
 */

#pragma once

#ifdef PDT_WRANGLE_WITH_LLVM

#  include <atomic>
#  include <cstdint>
#  include <cstdio>
#  include <memory>
#  include <mutex>
#  include <string>
#  include <vector>

#  include "llvm/ExecutionEngine/Orc/AbsoluteSymbols.h"
#  include "llvm/ExecutionEngine/Orc/LLJIT.h"
#  include "llvm/IR/IRBuilder.h"
#  include "llvm/IR/LLVMContext.h"
#  include "llvm/IR/Module.h"
#  include "llvm/IR/PassManager.h"
#  include "llvm/Passes/PassBuilder.h"
#  include "llvm/Support/TargetSelect.h"

#  include "pdt_wrangle_vm.hh"

namespace pdt_wrangle_jit {

/* ------------------------------------------------------------------ */
/** \name Runtime helpers                                               */
/* ------------------------------------------------------------------ */
/* 生成代码里的每次函数调用都是一次**直接**调用：这些 `extern "C"` 包装用绝对符号注册进
 * JITDylib（`absoluteSymbols`），所以不需要从可执行文件导出任何东西。 */

#  if defined(__GNUC__) || defined(__clang__)
#    define PDT_JIT_INLINE inline __attribute__((always_inline))
#  else
#    define PDT_JIT_INLINE __forceinline
#  endif

extern "C" inline float pdt_jit_fn1(const int which, const float a)
{
  return pdt_wrangle::detail::apply_fn1(pdt_wrangle::Fn1(which), a);
}

extern "C" inline float pdt_jit_fn2(const int which, const float a, const float b)
{
  return pdt_wrangle::detail::apply_fn2(pdt_wrangle::Fn2(which), a, b);
}

extern "C" inline float pdt_jit_fn3(const int which, const float a, const float b, const float c)
{
  return pdt_wrangle::detail::apply_fn3(pdt_wrangle::Fn3(which), a, b, c);
}

extern "C" inline float pdt_jit_rand(const float a)
{
  return pdt_wrangle::detail::hash_float(a);
}

extern "C" inline float pdt_jit_noise1(const float a)
{
  return pdt_wrangle::detail::value_noise(a, 0.0f, 0.0f);
}

extern "C" inline float pdt_jit_noise3(const float x, const float y, const float z)
{
  return pdt_wrangle::detail::value_noise(x, y, z);
}

/* ------------------------------------------------------------------ */
/** \name Eligibility                                                   */
/* ------------------------------------------------------------------ */

/**
 * The programs this backend can compile. Everything not listed here goes through the VM:
 * the explicit-index reads, the buffered writes, the topology calls and `chramp` all need
 * the host mid-run, and the rotation/matrix instructions are not lowered yet (they are rare
 * in the hot loops this backend exists for).
 */
inline bool eligible(const pdt_wrangle::Program &program)
{
  if (!program.ok()) {
    return false;
  }
  if (!program.constants.empty()) {
    /* `hoist_constants` took the literals out of the loop; the host seeds them into the
     * register file, so the JIT sees them as ordinary registers. */
  }
  for (const pdt_wrangle::Instr &instr : program.code) {
    switch (instr.op) {
      case pdt_wrangle::Op::LoadAttrIndex:
      case pdt_wrangle::Op::StoreAttrIndex:
      case pdt_wrangle::Op::AddPoint:
      case pdt_wrangle::Op::AddPrim:
      case pdt_wrangle::Op::RemovePoint:
      case pdt_wrangle::Op::RemovePrim:
      case pdt_wrangle::Op::CurveSample:
      case pdt_wrangle::Op::CopyQ:
      case pdt_wrangle::Op::QuatMultiply:
      case pdt_wrangle::Op::QuatRotateV:
      case pdt_wrangle::Op::QuatFromAxisAngle:
      case pdt_wrangle::Op::QuatFromEuler:
      case pdt_wrangle::Op::QuatToEuler:
      case pdt_wrangle::Op::QuatToAxisAngle:
      case pdt_wrangle::Op::QuatInvert:
      case pdt_wrangle::Op::QuatAlignVector:
      case pdt_wrangle::Op::QuatAxes:
      case pdt_wrangle::Op::QuatFromComponents:
      case pdt_wrangle::Op::QuatIdentity:
      case pdt_wrangle::Op::CopyM:
      case pdt_wrangle::Op::MatrixMultiply:
      case pdt_wrangle::Op::CombineTransform:
      case pdt_wrangle::Op::InvertMatrix:
      case pdt_wrangle::Op::TransposeMatrix:
      case pdt_wrangle::Op::MatrixDeterminant:
      case pdt_wrangle::Op::SeparateTransform:
      case pdt_wrangle::Op::MatrixIdentity:
      case pdt_wrangle::Op::MatrixColumn:
      case pdt_wrangle::Op::MatrixTransformV:
      case pdt_wrangle::Op::TGet:
      case pdt_wrangle::Op::TSet:
        return false;
      default:
        break;
    }
  }
  return true;
}

/**
 * Below this element count the compile itself dominates: a 1k-point geometry does about
 * 1 µs of work, while an ORC compile is milliseconds. Measured numbers and the reasoning
 * are in `28-*` §10.
 */
inline int element_threshold()
{
  return 4096;
}

/* ------------------------------------------------------------------ */
/** \name Compiled program                                              */
/* ------------------------------------------------------------------ */

/** `i32 (float *s, Vec3 *v, float *q, float *m, i32 step_budget)`; the `i32` result is a
 * `pdt_wrangle::RunStatus` (0 = Ok, 1 = BudgetExceeded). */
using EntryFn = int (*)(float *, pdt_wrangle::Vec3 *, float *, float *, int);

struct Entry {
  EntryFn fn = nullptr;
};

namespace detail {

using namespace llvm;

inline std::once_flag &init_flag()
{
  static std::once_flag flag;
  return flag;
}

inline std::unique_ptr<orc::LLJIT> &jit_instance()
{
  static std::unique_ptr<orc::LLJIT> jit;
  return jit;
}

inline std::mutex &jit_mutex()
{
  static std::mutex mutex;
  return mutex;
}

/** Compiles one program into a module and hands it to ORC. Returns null when LLVM reports
 * an error (which is a bug in this file, not in the user's code - the program is valid). */
inline EntryFn build(const pdt_wrangle::Program &program)
{
  std::call_once(init_flag(), []() {
    InitializeNativeTarget();
    InitializeNativeTargetAsmPrinter();
  });

  std::lock_guard<std::mutex> lock(jit_mutex());
  if (!jit_instance()) {
    auto created = orc::LLJITBuilder().create();
    if (!created) {
      return nullptr;
    }
    jit_instance() = std::move(*created);
    if (!jit_instance()) {
      return nullptr;
    }
    /* The generated code calls these six helpers by name; tying them to absolute addresses
     * means the JIT never has to resolve anything out of the process (no export table). */
    orc::SymbolMap symbols;
    const auto add = [&symbols](const char *name, auto *fn) {
      symbols[jit_instance()->mangleAndIntern(name)] = orc::ExecutorSymbolDef(
          orc::ExecutorAddr::fromPtr(fn), JITSymbolFlags::Exported);
    };
    add("pdt_jit_fn1", &pdt_jit_fn1);
    add("pdt_jit_fn2", &pdt_jit_fn2);
    add("pdt_jit_fn3", &pdt_jit_fn3);
    add("pdt_jit_rand", &pdt_jit_rand);
    add("pdt_jit_noise1", &pdt_jit_noise1);
    add("pdt_jit_noise3", &pdt_jit_noise3);
    if (auto error = jit_instance()->getMainJITDylib().define(orc::absoluteSymbols(symbols))) {
      return nullptr;
    }
  }

  auto context = std::make_unique<LLVMContext>();
  auto module = std::make_unique<Module>("pdt_wrangle", *context);
  IRBuilder<> builder(*context);
  IRBuilder<> *b = &builder;

  /* Every compiled program needs its own symbol: two modules that both define
   * `pdt_wrangle_run` in the same JITDylib are a duplicate-definition error, and the second
   * `lookup` would return the first program's code (measured: the second program silently
   * failed to build until this was made unique). */
  static std::atomic<unsigned> next_id{0};
  const std::string symbol_name = "pdt_wrangle_run_" + std::to_string(next_id.fetch_add(1));

  Type *f32 = b->getFloatTy();
  Type *i32 = b->getInt32Ty();
  Type *vec3 = StructType::get(*context, {f32, f32, f32});
  Type *void_ty = b->getVoidTy();

  PointerType *s_ptr_ty = PointerType::get(*context, 0);
  (void)s_ptr_ty;

  FunctionType *fn_type = FunctionType::get(
      i32, {b->getPtrTy(), b->getPtrTy(), b->getPtrTy(), b->getPtrTy(), i32}, false);
  Function *fn = Function::Create(fn_type, Function::ExternalLinkage, symbol_name, *module);

  auto arg_it = fn->arg_begin();
  Value *s_base = &*arg_it++;
  Value *v_base = &*arg_it++;
  Value *q_base = &*arg_it++;
  Value *m_base = &*arg_it++;
  Value *budget = &*arg_it++;
  s_base->setName("s");
  v_base->setName("v");
  q_base->setName("q");
  m_base->setName("m");
  budget->setName("budget");
  (void)q_base;
  (void)m_base;

  auto *entry_block = BasicBlock::Create(*context, "entry", fn);
  b->SetInsertPoint(entry_block);
  /* Loop budget: only backward edges are charged (see the file comment). */
  Value *steps = b->CreateAlloca(i32, nullptr, "steps");
  b->CreateStore(b->getInt32(0), steps);

  const std::vector<pdt_wrangle::Instr> &code = program.code;
  const int n = int(code.size());
  std::vector<BasicBlock *> blocks(size_t(n) + 1);
  for (int i = 0; i <= n; i++) {
    char name[32];
    std::snprintf(name, sizeof(name), "i%d", i);
    blocks[size_t(i)] = BasicBlock::Create(*context, name, fn);
  }
  b->CreateBr(blocks[0]);

  /* --- helpers ---------------------------------------------------- */
  const auto load_s = [&](const int reg) -> Value * {
    Value *address = b->CreateGEP(f32, s_base, b->getInt32(reg));
    return b->CreateLoad(f32, address);
  };
  const auto store_s = [&](const int reg, Value *value) {
    Value *address = b->CreateGEP(f32, s_base, b->getInt32(reg));
    b->CreateStore(value, address);
  };
  struct Vec {
    Value *x, *y, *z;
  };
  const auto load_v = [&](const int reg) -> Vec {
    Value *element = b->CreateGEP(vec3, v_base, b->getInt32(reg));
    Value *px = b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(0)});
    Value *py = b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(1)});
    Value *pz = b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(2)});
    return Vec{b->CreateLoad(f32, px), b->CreateLoad(f32, py), b->CreateLoad(f32, pz)};
  };
  const auto store_v = [&](const int reg, const Vec &value) {
    Value *element = b->CreateGEP(vec3, v_base, b->getInt32(reg));
    b->CreateStore(value.x, b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(0)}));
    b->CreateStore(value.y, b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(1)}));
    b->CreateStore(value.z, b->CreateGEP(vec3, element, {b->getInt32(0), b->getInt32(2)}));
  };
  const auto call1 = [&](const char *name, Value *value, const int which) -> Value * {
    FunctionCallee callee = module->getOrInsertFunction(
        name, FunctionType::get(f32, {i32, f32}, false));
    return b->CreateCall(callee, {b->getInt32(which), value});
  };
  const auto call2 = [&](const char *name, Value *a, Value *bv, const int which) -> Value * {
    FunctionCallee callee = module->getOrInsertFunction(
        name, FunctionType::get(f32, {i32, f32, f32}, false));
    return b->CreateCall(callee, {b->getInt32(which), a, bv});
  };
  const auto call3 = [&](const char *name, Value *a, Value *bv, Value *cv, const int which)
      -> Value * {
    FunctionCallee callee = module->getOrInsertFunction(
        name, FunctionType::get(f32, {i32, f32, f32, f32}, false));
    return b->CreateCall(callee, {b->getInt32(which), a, bv, cv});
  };
  const auto call1f = [&](const char *name, Value *a) -> Value * {
    FunctionCallee callee = module->getOrInsertFunction(
        name, FunctionType::get(f32, {f32}, false));
    return b->CreateCall(callee, {a});
  };
  const auto call3f = [&](const char *name, Value *a, Value *bv, Value *cv) -> Value * {
    FunctionCallee callee = module->getOrInsertFunction(
        name, FunctionType::get(f32, {f32, f32, f32}, false));
    return b->CreateCall(callee, {a, bv, cv});
  };
  /* A float 1.0 / 0.0 from an i1. */
  const auto fc = [&](const double v) -> Constant * { return ConstantFP::get(f32, v); };
  const auto to_f = [&](Value *predicate) -> Value * {
    return b->CreateSelect(predicate, fc(1.0), fc(0.0));
  };
  /* `x*x + y*y + z*z`, **parenthesised exactly like the C++ in `run()`**: `(x*x + y*y) + z*z`.
   * The other association rounds differently in the last bit (measured: 1.19e-07 on
   * `normalize()` before this was matched). */
  const auto sum_squares = [&](const Vec &a) -> Value * {
    return b->CreateFAdd(b->CreateFAdd(b->CreateFMul(a.x, a.x), b->CreateFMul(a.y, a.y)),
                         b->CreateFMul(a.z, a.z));
  };

  /* --- budget on a backward edge ---------------------------------- */
  const auto emit_backward_check = [&](const int from, const int target) {
    /* steps += (from - target + 1); if (steps > budget) return BudgetExceeded; */
    Value *charge = b->getInt32(from - target + 1);
    Value *next_steps = b->CreateAdd(b->CreateLoad(i32, steps), charge);
    b->CreateStore(next_steps, steps);
    Value *over = b->CreateICmpSGT(next_steps, budget, "over");
    BasicBlock *over_block = BasicBlock::Create(*context, "budget", fn);
    BasicBlock *ok_block = BasicBlock::Create(*context, "under", fn);
    b->CreateCondBr(over, over_block, ok_block);
    b->SetInsertPoint(over_block);
    b->CreateRet(b->getInt32(1));
    b->SetInsertPoint(ok_block);
  };

  /* --- one instruction at a time ---------------------------------- */
  for (int i = 0; i < n; i++) {
    const pdt_wrangle::Instr &instr = code[size_t(i)];
    b->SetInsertPoint(blocks[size_t(i)]);
    bool terminated = false;

    switch (instr.op) {
      case pdt_wrangle::Op::Halt:
        b->CreateRet(b->getInt32(0));
        terminated = true;
        break;
      case pdt_wrangle::Op::LoadF:
        store_s(instr.dst, fc(instr.fimm));
        break;
      case pdt_wrangle::Op::CopyF:
        store_s(instr.dst, load_s(instr.a));
        break;
      case pdt_wrangle::Op::AddF:
        store_s(instr.dst, b->CreateFAdd(load_s(instr.a), load_s(instr.b)));
        break;
      case pdt_wrangle::Op::SubF:
        store_s(instr.dst, b->CreateFSub(load_s(instr.a), load_s(instr.b)));
        break;
      case pdt_wrangle::Op::MulF:
        store_s(instr.dst, b->CreateFMul(load_s(instr.a), load_s(instr.b)));
        break;
      case pdt_wrangle::Op::DivF:
        store_s(instr.dst, b->CreateFDiv(load_s(instr.a), load_s(instr.b)));
        break;
      case pdt_wrangle::Op::ModF:
        store_s(instr.dst, b->CreateFRem(load_s(instr.a), load_s(instr.b)));
        break;
      case pdt_wrangle::Op::NegF:
        store_s(instr.dst, b->CreateFNeg(load_s(instr.a)));
        break;
      case pdt_wrangle::Op::TruncF: {
        FunctionCallee trunc = module->getOrInsertFunction(
            "llvm.trunc.f32", FunctionType::get(f32, {f32}, false));
        store_s(instr.dst, b->CreateCall(trunc, {load_s(instr.a)}));
        break;
      }
      case pdt_wrangle::Op::IncF:
        store_s(instr.dst, b->CreateFAdd(load_s(instr.a), fc(1.0)));
        break;
      case pdt_wrangle::Op::DecF:
        store_s(instr.dst, b->CreateFSub(load_s(instr.a), fc(1.0)));
        break;
      case pdt_wrangle::Op::IncI: {
        FunctionCallee trunc = module->getOrInsertFunction(
            "llvm.trunc.f32", FunctionType::get(f32, {f32}, false));
        store_s(instr.dst, b->CreateCall(trunc, {b->CreateFAdd(load_s(instr.a), fc(1.0))}));
        break;
      }
      case pdt_wrangle::Op::DecI: {
        FunctionCallee trunc = module->getOrInsertFunction(
            "llvm.trunc.f32", FunctionType::get(f32, {f32}, false));
        store_s(instr.dst, b->CreateCall(trunc, {b->CreateFSub(load_s(instr.a), fc(1.0))}));
        break;
      }
      case pdt_wrangle::Op::CopyV: {
        store_v(instr.dst, load_v(instr.a));
        break;
      }
      case pdt_wrangle::Op::MakeV:
        store_v(instr.dst, Vec{load_s(instr.a), load_s(instr.b), load_s(instr.c)});
        break;
      case pdt_wrangle::Op::AddV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst, Vec{b->CreateFAdd(a.x, c.x), b->CreateFAdd(a.y, c.y),
                               b->CreateFAdd(a.z, c.z)});
        break;
      }
      case pdt_wrangle::Op::SubV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst, Vec{b->CreateFSub(a.x, c.x), b->CreateFSub(a.y, c.y),
                               b->CreateFSub(a.z, c.z)});
        break;
      }
      case pdt_wrangle::Op::MulV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst, Vec{b->CreateFMul(a.x, c.x), b->CreateFMul(a.y, c.y),
                               b->CreateFMul(a.z, c.z)});
        break;
      }
      case pdt_wrangle::Op::DivV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst, Vec{b->CreateFDiv(a.x, c.x), b->CreateFDiv(a.y, c.y),
                               b->CreateFDiv(a.z, c.z)});
        break;
      }
      case pdt_wrangle::Op::NegV: {
        const Vec a = load_v(instr.a);
        store_v(instr.dst, Vec{b->CreateFNeg(a.x), b->CreateFNeg(a.y), b->CreateFNeg(a.z)});
        break;
      }
      case pdt_wrangle::Op::AddVF: {
        const Vec a = load_v(instr.a);
        Value *value = load_s(instr.b);
        store_v(instr.dst, Vec{b->CreateFAdd(a.x, value), b->CreateFAdd(a.y, value),
                               b->CreateFAdd(a.z, value)});
        break;
      }
      case pdt_wrangle::Op::SubVF: {
        const Vec a = load_v(instr.a);
        Value *value = load_s(instr.b);
        store_v(instr.dst, Vec{b->CreateFSub(a.x, value), b->CreateFSub(a.y, value),
                               b->CreateFSub(a.z, value)});
        break;
      }
      case pdt_wrangle::Op::MulVF: {
        const Vec a = load_v(instr.a);
        Value *value = load_s(instr.b);
        store_v(instr.dst, Vec{b->CreateFMul(a.x, value), b->CreateFMul(a.y, value),
                               b->CreateFMul(a.z, value)});
        break;
      }
      case pdt_wrangle::Op::DivVF: {
        const Vec a = load_v(instr.a);
        Value *value = load_s(instr.b);
        store_v(instr.dst, Vec{b->CreateFDiv(a.x, value), b->CreateFDiv(a.y, value),
                               b->CreateFDiv(a.z, value)});
        break;
      }
      case pdt_wrangle::Op::SubFV: {
        const Vec c = load_v(instr.b);
        Value *value = load_s(instr.a);
        store_v(instr.dst, Vec{b->CreateFSub(value, c.x), b->CreateFSub(value, c.y),
                               b->CreateFSub(value, c.z)});
        break;
      }
      case pdt_wrangle::Op::DivFV: {
        const Vec c = load_v(instr.b);
        Value *value = load_s(instr.a);
        store_v(instr.dst, Vec{b->CreateFDiv(value, c.x), b->CreateFDiv(value, c.y),
                               b->CreateFDiv(value, c.z)});
        break;
      }
      case pdt_wrangle::Op::CallF1:
        store_s(instr.dst, call1("pdt_jit_fn1", load_s(instr.a), instr.imm));
        break;
      case pdt_wrangle::Op::CallF2:
        store_s(instr.dst, call2("pdt_jit_fn2", load_s(instr.a), load_s(instr.b), instr.imm));
        break;
      case pdt_wrangle::Op::CallF3:
        store_s(instr.dst,
                call3("pdt_jit_fn3", load_s(instr.a), load_s(instr.b), load_s(instr.c),
                      instr.imm));
        break;
      case pdt_wrangle::Op::MapV1: {
        const Vec a = load_v(instr.a);
        store_v(instr.dst,
                Vec{call1("pdt_jit_fn1", a.x, instr.imm), call1("pdt_jit_fn1", a.y, instr.imm),
                    call1("pdt_jit_fn1", a.z, instr.imm)});
        break;
      }
      case pdt_wrangle::Op::MapV2: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst,
                Vec{call2("pdt_jit_fn2", a.x, c.x, instr.imm),
                    call2("pdt_jit_fn2", a.y, c.y, instr.imm),
                    call2("pdt_jit_fn2", a.z, c.z, instr.imm)});
        break;
      }
      case pdt_wrangle::Op::MapV2S: {
        const Vec a = load_v(instr.a);
        Value *value = load_s(instr.b);
        store_v(instr.dst,
                Vec{call2("pdt_jit_fn2", a.x, value, instr.imm),
                    call2("pdt_jit_fn2", a.y, value, instr.imm),
                    call2("pdt_jit_fn2", a.z, value, instr.imm)});
        break;
      }
      case pdt_wrangle::Op::LenV: {
        const Vec a = load_v(instr.a);
        Value *sum = sum_squares(a);
        FunctionCallee sqrt = module->getOrInsertFunction(
            "llvm.sqrt.f32", FunctionType::get(f32, {f32}, false));
        store_s(instr.dst, b->CreateCall(sqrt, {sum}));
        break;
      }
      case pdt_wrangle::Op::LenSqV: {
        store_s(instr.dst, sum_squares(load_v(instr.a)));
        break;
      }
      case pdt_wrangle::Op::DistV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        const Vec d{b->CreateFSub(a.x, c.x), b->CreateFSub(a.y, c.y), b->CreateFSub(a.z, c.z)};
        Value *sum = sum_squares(d);
        FunctionCallee sqrt = module->getOrInsertFunction(
            "llvm.sqrt.f32", FunctionType::get(f32, {f32}, false));
        store_s(instr.dst, b->CreateCall(sqrt, {sum}));
        break;
      }
      case pdt_wrangle::Op::DotV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_s(instr.dst,
                b->CreateFAdd(b->CreateFAdd(b->CreateFMul(a.x, c.x), b->CreateFMul(a.y, c.y)),
                              b->CreateFMul(a.z, c.z)));
        break;
      }
      case pdt_wrangle::Op::CrossV: {
        const Vec a = load_v(instr.a), c = load_v(instr.b);
        store_v(instr.dst,
                Vec{b->CreateFSub(b->CreateFMul(a.y, c.z), b->CreateFMul(a.z, c.y)),
                    b->CreateFSub(b->CreateFMul(a.z, c.x), b->CreateFMul(a.x, c.z)),
                    b->CreateFSub(b->CreateFMul(a.x, c.y), b->CreateFMul(a.y, c.x))});
        break;
      }
      case pdt_wrangle::Op::NormalizeV: {
        const Vec a = load_v(instr.a);
        FunctionCallee sqrt = module->getOrInsertFunction(
            "llvm.sqrt.f32", FunctionType::get(f32, {f32}, false));
        Value *length = b->CreateCall(sqrt, {sum_squares(a)});
        Value *nonzero = b->CreateFCmpOGT(length, fc(0.0));
        const auto safe_div = [&](Value *component) {
          return b->CreateSelect(nonzero, b->CreateFDiv(component, length), fc(0.0));
        };
        store_v(instr.dst, Vec{safe_div(a.x), safe_div(a.y), safe_div(a.z)});
        break;
      }
      case pdt_wrangle::Op::LtF:
        store_s(instr.dst, to_f(b->CreateFCmpOLT(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::LeF:
        store_s(instr.dst, to_f(b->CreateFCmpOLE(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::GtF:
        store_s(instr.dst, to_f(b->CreateFCmpOGT(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::GeF:
        store_s(instr.dst, to_f(b->CreateFCmpOGE(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::EqF:
        store_s(instr.dst, to_f(b->CreateFCmpOEQ(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::NeF:
        store_s(instr.dst, to_f(b->CreateFCmpONE(load_s(instr.a), load_s(instr.b))));
        break;
      case pdt_wrangle::Op::AndI:
        store_s(instr.dst,
                to_f(b->CreateAnd(b->CreateFCmpUNE(load_s(instr.a), fc(0.0)),
                                  b->CreateFCmpUNE(load_s(instr.b), fc(0.0)))));
        break;
      case pdt_wrangle::Op::OrI:
        store_s(instr.dst,
                to_f(b->CreateOr(b->CreateFCmpUNE(load_s(instr.a), fc(0.0)),
                                 b->CreateFCmpUNE(load_s(instr.b), fc(0.0)))));
        break;
      case pdt_wrangle::Op::NotI:
        store_s(instr.dst, to_f(b->CreateFCmpUEQ(load_s(instr.a), fc(0.0))));
        break;
      case pdt_wrangle::Op::VGet: {
        const Vec a = load_v(instr.a);
        store_s(instr.dst, instr.imm == 0 ? a.x : (instr.imm == 1 ? a.y : a.z));
        break;
      }
      case pdt_wrangle::Op::VSet: {
        Vec out = load_v(instr.a);
        Value *value = load_s(instr.b);
        if (instr.imm == 0) {
          out.x = value;
        }
        else if (instr.imm == 1) {
          out.y = value;
        }
        else {
          out.z = value;
        }
        store_v(instr.dst, out);
        break;
      }
      case pdt_wrangle::Op::RandF:
        store_s(instr.dst, call1f("pdt_jit_rand", load_s(instr.a)));
        break;
      case pdt_wrangle::Op::NoiseF:
        store_s(instr.dst, call1f("pdt_jit_noise1", load_s(instr.a)));
        break;
      case pdt_wrangle::Op::NoiseV: {
        const Vec a = load_v(instr.a);
        store_s(instr.dst, call3f("pdt_jit_noise3", a.x, a.y, a.z));
        break;
      }
      case pdt_wrangle::Op::Jmp: {
        if (instr.imm <= i) {
          emit_backward_check(i, instr.imm);
          b->CreateBr(blocks[size_t(instr.imm)]);
        }
        else {
          b->CreateBr(blocks[size_t(instr.imm)]);
        }
        terminated = true;
        break;
      }
      case pdt_wrangle::Op::JmpIfZero: {
        Value *taken = b->CreateFCmpOEQ(load_s(instr.a), fc(0.0));
        BasicBlock *taken_block = blocks[size_t(instr.imm)];
        BasicBlock *fall_block = blocks[size_t(i) + 1];
        if (instr.imm <= i) {
          /* Charge before branching on the backward edge, but only on the taken path. */
          BasicBlock *check_block = BasicBlock::Create(*context, "backedge", fn);
          b->CreateCondBr(taken, check_block, fall_block);
          b->SetInsertPoint(check_block);
          emit_backward_check(i, instr.imm);
          b->CreateBr(taken_block);
        }
        else {
          b->CreateCondBr(taken, taken_block, fall_block);
        }
        terminated = true;
        break;
      }
      default:
        /* Not lowered (eligibility should have refused this program). */
        b->CreateRet(b->getInt32(0));
        terminated = true;
        break;
    }

    if (!terminated) {
      b->CreateBr(blocks[size_t(i) + 1]);
    }
  }

  /* Fallthrough past the last instruction behaves like `Halt`. */
  b->SetInsertPoint(blocks[size_t(n)]);
  b->CreateRet(b->getInt32(0));

  /* A light pipeline: fold the constant registers, then let SLP try the 3-wide vector
   * math (it is scalarized above because the register file is memory). No fast-math flags
   * are set anywhere, so SLP cannot reassociate the results. */
  {
    LoopAnalysisManager lam;
    FunctionAnalysisManager fam;
    CGSCCAnalysisManager cgam;
    ModuleAnalysisManager mam;
    PassBuilder pb;
    pb.registerModuleAnalyses(mam);
    pb.registerCGSCCAnalyses(cgam);
    pb.registerFunctionAnalyses(fam);
    pb.registerLoopAnalyses(lam);
    pb.crossRegisterProxies(lam, fam, cgam, mam);
    ModulePassManager mpm = pb.buildPerModuleDefaultPipeline(OptimizationLevel::O2);
    mpm.run(*module, mam);
  }

  auto thread_safe = orc::ThreadSafeModule(std::move(module), std::move(context));
  if (auto error = jit_instance()->addIRModule(std::move(thread_safe))) {
    return nullptr;
  }
  auto symbol = jit_instance()->lookup(symbol_name);
  if (!symbol) {
    return nullptr;
  }
  return symbol->toPtr<EntryFn>();
}

}  // namespace detail

/**
 * Compiles `program` and returns its entry point, or null when the program is not eligible
 * (or when LLVM reports an error). Compilation is cached by the caller - this always builds.
 */
inline EntryFn compile(const pdt_wrangle::Program &program)
{
  if (!eligible(program)) {
    return nullptr;
  }
  return detail::build(program);
}

/** Runs a compiled entry on `frame`. Mirrors `pdt_wrangle::run()`'s status contract. */
inline pdt_wrangle::RunStatus run(const EntryFn fn,
                                  pdt_wrangle::Frame &frame,
                                  const uint32_t step_budget = pdt_wrangle::default_step_budget)
{
  const int status = fn(frame.s.data(),
                        frame.v.data(),
                        frame.q.data(),
                        frame.m.data(),
                        int32_t(step_budget));
  return status == 0 ? pdt_wrangle::RunStatus::Ok : pdt_wrangle::RunStatus::BudgetExceeded;
}

}  // namespace pdt_wrangle_jit

#endif /* PDT_WRANGLE_WITH_LLVM */
