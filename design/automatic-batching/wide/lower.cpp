// A laboratory experiment for the pinned compiler and reviewed fixtures only.
// The production check must happen before type, loan, cleanup and effect erasure.
#include "llvm/Analysis/ValueTracking.h"
#include "llvm/IR/Dominators.h"
#include "llvm/IR/CFG.h"
#include "llvm/IR/IRBuilder.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/IntrinsicInst.h"
#include "llvm/IR/Verifier.h"
#include "llvm/IRReader/IRReader.h"
#include "llvm/Support/SourceMgr.h"
#include "llvm/Support/FileSystem.h"
#include "llvm/Transforms/Utils/Cloning.h"
#include "llvm/Transforms/Utils/Local.h"
#include "llvm/Transforms/Utils/BasicBlockUtils.h"
#include "llvm/Passes/PassBuilder.h"
#include "llvm/Transforms/Scalar/SROA.h"
#include "llvm/Transforms/Scalar/DCE.h"
#include "llvm/Transforms/InstCombine/InstCombine.h"
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <vector>
using namespace llvm;
using std::string;
using std::vector;

[[noreturn]] static void refuse(const Twine &reason, Value *at=nullptr) {
    errs()<<"refused: "<<reason<<"\n";
    if (at) { at->print(errs()); errs()<<"\n"; }
    std::exit(2);
}
static void require(bool ok, const Twine &what, Value *v=nullptr) {
    if (!ok) refuse(what,v);
}
struct Symbol { string pkg,ns,member,id; };
static std::map<string,Symbol> symbols;
static Symbol sym(Function *f) {
    if (!f || !f->getName().starts_with("blood$")) return {};
    auto it=symbols.find(f->getName().rsplit('$').second.str());
    return it==symbols.end()? Symbol{}:it->second;
}
static bool is(Function *f, StringRef name) {
    auto s=sym(f);
    return s.pkg=="dataloader" && s.ns=="dataloader" && s.member==name;
}
static vector<CallInst *> calls(Function *f) {
    vector<CallInst*> out;
    for (auto &i:instructions(f)) if (auto *c=dyn_cast<CallInst>(&i)) out.push_back(c);
    return out;
}
static CallInst *getCall(Function *f, StringRef name) {
    CallInst *one=nullptr;
    for (CallInst *c:calls(f)) if (is(c->getCalledFunction(),name)) {
        require(!one, "ambiguous primitive "+name,c);
        one=c;
    }
    require(one,"missing primitive "+name+" in "+f->getName());
    return one;
}
static Function *specialize(Function *f,StringRef label) {
    require(!f->isDeclaration(),"missing body "+f->getName());
    ValueToValueMapTy map;
    auto *dup=CloneFunction(f,map);
    dup->setName(label);
    dup->setLinkage(GlobalValue::InternalLinkage);
    dup->setComdat(nullptr);
    dup->setVisibility(GlobalValue::DefaultVisibility);
    return dup;
}
static void substitute(CallInst *c, Value *v) {
    if (!c->getType()->isVoidTy()) c->replaceAllUsesWith(v);
    c->eraseFromParent();
}
static CallInst *invoke(IRBuilder<> &b, Function *f, ArrayRef<Value*> args) {
    require(f->arg_size()==args.size(),"unexpected argument count "+f->getName());
    for (unsigned i=0;i<args.size();i++)
        require(f->getArg(i)->getType()==args[i]->getType(),"incompatible argument "+f->getName());
    auto *c=b.CreateCall(f,args);
    c->setCallingConv(f->getCallingConv());
    if (f->hasStructRetAttr())
        c->addParamAttr(0,Attribute::getWithStructRetType(f->getContext(),f->getArg(0)->getParamStructRetType()));
    return c;
}
struct Closure { Function *code; Value *env; };
static Closure closureAt(CallInst *site, Value *ptr, unsigned depth=0) {
    require(depth<3,"callback copy cycle",ptr);
    auto *slot=dyn_cast<AllocaInst>(ptr->stripPointerCasts());
    require(slot,"expected a closed callback",ptr);
    StoreInst *store=nullptr;
    MemCpyInst *copy=nullptr;
    for (auto &i:instructions(site->getFunction())) {
        if (auto *s=dyn_cast<StoreInst>(&i); s && s->getPointerOperand()->stripPointerCasts()==slot) {
            require(!store && !copy && s->isSimple(),"mutable callback",s);
            store=s;
        }
        if (auto *cp=dyn_cast<MemCpyInst>(&i); cp && cp->getDest()==slot) {
            auto *len=dyn_cast<ConstantInt>(cp->getLength());
            require(!store && !copy && !cp->isVolatile() && len && len->equalsInt(16),"unknown callback copy",cp);
            copy=cp;
        }
    }
    DominatorTree dt(*site->getFunction());
    if (copy) {
        require(dt.dominates(copy,site),"callback copy does not dominate use",site);
        return closureAt(copy,copy->getSource(),depth+1);
    }
    require(store && dt.dominates(store,site),"callback initialization does not dominate the call",site);
    auto get=[&](Value *v,unsigned field)->Value* {
        while (auto *ins=dyn_cast<InsertValueInst>(v)) {
            if (ins->getIndices()[0]==field) return ins->getInsertedValueOperand();
            v=ins->getAggregateOperand();
        }
        if (auto *agg=dyn_cast<Constant>(v)) return agg->getAggregateElement(field);
        refuse("unknown callback target",v);
    };
    auto *code=dyn_cast_or_null<Function>(get(store->getValueOperand(),0));
    require(code && code->getName().starts_with("qfnthunk_") && !code->isDeclaration(),"unresolved callback",store);
    auto *env=get(store->getValueOperand(),1);
    require(env,"unknown environment",store);
    return {code,env};
}

// Recover the exact root environment position of each hidden provider argument.
// A source can only close over invariant group capabilities in this experiment.
static unsigned provenance(Value *p, Function *step, Instruction *capture, DominatorTree &dt) {
    // A hidden integer provider parameter travels by value and is copied
    // back to a slot before a closure captures it. Accept only an unmodified
    // chain of loads and single dominating stores from the root environment.
    Instruction *use=capture;
    for (unsigned depth=0;auto *slot=dyn_cast<AllocaInst>(p);depth++) {
        require(depth<32 && slot->getAllocatedType()->isIntegerTy(64),"non-scalar or oversized capture chain",slot);
        StoreInst *def=nullptr;
        for (auto *user:slot->users()) {
            if (user==capture || isa<LoadInst>(user)) continue;
            auto *write=dyn_cast<StoreInst>(user);
            require(write && write->getPointerOperand()==slot && !def && write->isSimple(),"unknown scalar origin",slot);
            def=write;
        }
        require(def && dt.dominates(def,use),"uninitialized capture",slot);
        auto *read=dyn_cast<LoadInst>(def->getValueOperand());
        require(read && read->isSimple() && read->getType()==slot->getAllocatedType(),"item-dependent scalar capture",def);
        p=read->getPointerOperand();
        use=read;
    }
    auto *load=dyn_cast<LoadInst>(p);
    require(load && load->getType()->isPointerTy() && load->isSimple(),"per-item capture or local provider",p);
    int64_t offset=0;
    const auto &dl=step->getDataLayout();
    auto *base=GetPointerBaseWithConstantOffset(load->getPointerOperand(),offset,dl);
    auto *env=dyn_cast<ExtractValueInst>(base);
    require(env && env->getIndices()[0]==1,"capture is not a stable group binding",base);
    auto *pair=dyn_cast<LoadInst>(env->getAggregateOperand());
    require(pair && pair->getPointerOperand()->stripPointerCasts()==step->getArg(1),"capture is not from this group",env);
    require(offset>=0 && offset%8==0,"invalid provider slot");
    return offset/8;
}
static void captureBindings(CallInst *c, Closure fetch, vector<unsigned> &caps) {
    if (isa<ConstantPointerNull>(fetch.env)) return;
    auto *env=dyn_cast<AllocaInst>(fetch.env);
    require(env && env->getAllocatedType()->isArrayTy(),"unsupported source closure environment",fetch.env);
    auto *step=c->getFunction();
    const auto &dl=step->getDataLayout();
    DominatorTree dt(*step);
    std::map<unsigned,unsigned> bindings;
    for (auto &i:instructions(step)) if (auto *s=dyn_cast<StoreInst>(&i)) {
        int64_t offset=0;
        if (GetPointerBaseWithConstantOffset(s->getPointerOperand(),offset,dl)!=env) continue;
        require(dt.dominates(s,c) && offset>=0 && offset%8==0 && !bindings.count(offset/8),
                "ambiguous provider binding",s);
        bindings[offset/8]=provenance(s->getValueOperand(),step,s,dt);
    }
    require(bindings.size()==env->getAllocatedType()->getArrayNumElements(),"incomplete provider environment");
    for (unsigned j=0;j<bindings.size();j++) {
        require(bindings.count(j),"provider binding gap");
        caps.push_back(bindings.at(j));
    }
}

static string fnid(Function *f) {return "fn_"+f->getName().rsplit('$').second.str();}
using Location=std::pair<unsigned,unsigned>;
struct ReadSite {
    string expression,load,kind;
    std::map<std::pair<string,string>,string> targets;
};
static std::map<string,std::map<Location,ReadSite>> reads;
static std::set<string> groups;
static string adapterID(Function *f) {
    require(f->getName().starts_with("qfnthunk_"),"unknown callback adapter",f);
    return "fn_"+f->getName().drop_front(9).str();
}

// This fixture uses unoptimized emission in BIR block/instruction order.
// Require a one-to-one correspondence before any call is cloned or inlined.
// A production compiler must retain expression identity through lowering.
static void markReadSites(Module &m) {
    auto &ctx=m.getContext();
    for (auto &f:m) {
        if(f.isDeclaration() || sym(&f).id.empty()) continue;
        auto owner=fnid(&f);
        auto expected=reads.find(owner);
        if(expected==reads.end()) continue; // e.g. ungrouped singleton
        auto &sites=expected->second;
        auto next=sites.begin();
        std::set<string> origins;
        for (auto *c:calls(&f)) if (is(c->getCalledFunction(),"load")) {
            require(c->arg_size()>=3 && next!=sites.end(),"unidentified read site",c);
            auto &[pos,proof]=*next++;
            auto *fetch=c->getArgOperand(c->arg_size()-1)->stripPointerCasts();
            require(proof.load==fnid(c->getCalledFunction()) &&
                    proof.kind==(isa<Argument>(fetch)?"parameter":"direct"),
                    "IR and BIR disagree on read specialization",c);
            require(origins.insert(proof.expression).second,"duplicated read origin before inlining",c);
            c->setMetadata("gb.read",MDNode::get(ctx,{
                MDString::get(ctx,owner), MDString::get(ctx,std::to_string(pos.first)),
                MDString::get(ctx,std::to_string(pos.second))}));
        }
        require(next==sites.end(),"missing read before inlining",&f);
    }
}

// The BIR proof checks that the named function value is a capture-free
// adapter with a terminal body. Match both code edges after linking.
static Function *readerEdge(Function *f) {
    Function *next=nullptr;
    for (auto *c:calls(f)) {
        if (isa<IntrinsicInst>(c)) continue;
        require(!next && c->getCalledFunction(),"ambiguous named reader",c);
        next=c->getCalledFunction();
    }
    require(next && !next->isDeclaration() && !sym(next).id.empty(),"missing named reader",f);
    return next;
}
static string readIdentity(CallInst *c, Closure fetch,const string &group) {
    auto *md=c->getMetadata("gb.read");
    require(md && md->getNumOperands()==3,"lost read identity",c);
    auto field=[&](unsigned i){return cast<MDString>(md->getOperand(i))->getString().str();};
    auto &proof=reads.at(field(0)).at({std::stoul(field(1)),std::stoul(field(2))});
    auto code=adapterID(fetch.code);
    auto it=proof.targets.find({group,code});
    require(it!=proof.targets.end(),"unverified fetch for this group and expression",c);
    if (proof.kind=="parameter") {
        require(isa<ConstantPointerNull>(fetch.env),"capturing forwarded reader",c);
        auto *adapter=readerEdge(fetch.code);
        require(fnid(adapter)==code && fnid(readerEdge(adapter))==it->second,
                "IR and BIR disagree on the resolved fetch target",c);
    } else {
        require(it->second==code,"mismatched direct reader proof",c);
    }
    return field(0)+":"+proof.expression+":"+proof.load+":"+it->second;
}
static void inlineCall(CallInst *c) {
    InlineFunctionInfo ifi;
    auto res=InlineFunction(*c,ifi,false,nullptr,false);
    if (!res.isSuccess()) refuse(res.getFailureReason(),c);
}
static std::set<Function*> suspending;
static void mark(Module &m) {
    for (auto &f:m) if (is(&f,"load")) suspending.insert(&f);
    bool changed=true;
    while (changed) {
        changed=false;
        for (auto &f:m) {
            if (suspending.count(&f) || is(&f,"map") || is(&f,"waves")) continue;
            for (auto *c:calls(&f)) if (suspending.count(c->getCalledFunction())) {
                suspending.insert(&f); changed=true; break;
            }
        }
    }
}
// The lab checks a switch. Production uses the generated operation IDs
// and specialized effect summaries before erasing types.
static vector<uint64_t> readsMask(Function *callback,size_t words) {
    vector<uint64_t> mask(words);
    if(!suspending.count(callback)) return mask;
    Function *read=callback;
    for(unsigned d=0;!StringRef(sym(read).member).ends_with(".read_job");++d) {
        require(d<4,"cannot locate the generated read job",read);
        Function *next=nullptr;
        for(auto *c:calls(read)) if(suspending.count(c->getCalledFunction())) {
            require(!next,"ambiguous generated read job",read);
            next=c->getCalledFunction();
        }
        require(next,"missing generated read job",read);
        read=next;
    }
    SwitchInst *sw=nullptr;
    for(auto &bb:*read) if(auto *it=dyn_cast<SwitchInst>(bb.getTerminator())) {
        if(!it->getCondition()->getType()->isIntegerTy(64)) continue;
        require(!sw,"ambiguous read selection",read);
        sw=it;
    }
    require(sw,"unknown read selection",read);
    DominatorTree dt(*read);
    bool any=false;
    for(auto *c:calls(read)) if(suspending.count(c->getCalledFunction())) {
        bool found=false;
        require(!dt.dominates(sw->getDefaultDest(),c->getParent()),"read in default arm",c);
        for(auto arm:sw->cases()) if(dt.dominates(arm.getCaseSuccessor(),c->getParent())) {
            uint64_t idx=arm.getCaseValue()->getZExtValue();
            require(idx && idx/64<words,"operation index out of range",c);
            mask[idx/64]|=UINT64_C(1)<<(idx%64);
            found=true;
            any=true;
        }
        require(found,"unidentified read in operation",c);
    }
    require(any,"read summary is empty",read);
    return mask;
}
static void expand(Function *step, Function *callback) {
    CallInst *run=nullptr;
    for (auto *c:calls(step)) if (!c->getCalledFunction()) {
        require(!run,"multiple callback invocations",c);
        run=c;
    }
    require(run && run->getFunctionType()==callback->getFunctionType(),"step ABI mismatch");
    run->setCalledFunction(callback);
    inlineCall(run);
    for (unsigned depth=0;;depth++) {
        require(depth<256,"recursive or oversized suspension graph");
        CallInst *next=nullptr;
        for (auto *c:calls(step)) {
            auto *callee=c->getCalledFunction();
            require(callee,"unresolved indirect call",c);
            require(!is(callee,"map") && !is(callee,"waves"),"nested group requires an explicit boundary",c);
            if (suspending.count(callee) && !is(callee,"load")) {
                auto s=sym(callee);
                require(!s.id.empty() && !callee->isDeclaration(),"unaudited suspension path",c);
                errs()<<" "<<s.ns<<"."<<s.member;
                next=c; break;
            }
        }
        if (!next) break;
        inlineCall(next);
    }
    errs()<<"\n";
    removeUnreachableBlocks(*step);
    vector<Instruction*> erase;
    for (auto &i:instructions(step)) {
        i.setMetadata(LLVMContext::MD_alias_scope,nullptr);
        i.setMetadata(LLVMContext::MD_noalias,nullptr);
        if (isa<LifetimeIntrinsic>(i) || isa<NoAliasScopeDeclInst>(i) || isa<AssumeInst>(i)) erase.push_back(&i);
        if (auto *c=dyn_cast<CallInst>(&i)) c->setTailCallKind(CallInst::TCK_None);
    }
    for (auto *i:erase) i->eraseFromParent();
}

struct Source {
    Function *fresh,*queue,*ready,*dispatch,*answer,*discard;
    Function *fetch;
    string identity;
    vector<unsigned> caps;
    unsigned anchor;
    uint64_t offset,slot,route,end;
    vector<unsigned> peers;
    Source(Function *load,Function *thunk,const string &site,const vector<unsigned> &bindings,uint64_t start,unsigned origin)
        :fetch(thunk),identity(site),caps(bindings),anchor(origin) {
        fresh=getCall(load,"fresh")->getCalledFunction();
        queue=getCall(load,"queue")->getCalledFunction();
        ready=getCall(load,"ready")->getCalledFunction();
        dispatch=getCall(load,"dispatch")->getCalledFunction();
        answer=getCall(load,"answer")->getCalledFunction();
        discard=getCall(load,"discard")->getCalledFunction();
        auto *ret=fresh->getArg(0)->getParamStructRetType();
        const auto &dl=load->getDataLayout();
        require(ret && dl.getABITypeAlign(ret)<=Align(8),"unsupported store representation");
        offset=start;
        slot=offset+alignTo(dl.getTypeAllocSize(ret).getFixedValue(),8);
        route=slot+16+8*caps.size();
        end=route+8;
        bool reportsWaiter=dispatch->getReturnType()->isIntegerTy(64);
        require(queue->arg_size()==(reportsWaiter?4:3) && queue->getReturnType()->isIntegerTy(64),"unsupported key convention");
        require(ready->arg_size()==2 && ready->getReturnType()->isIntegerTy(1),"unsupported ready convention");
        require(answer->hasStructRetAttr()==load->hasStructRetAttr() && answer->getReturnType()==load->getReturnType(),"incorrect answer convention");
    }
};
static Value *at(IRBuilder<> &b, Value *base, uint64_t offset) {
    return b.CreateConstGEP1_64(b.getInt8Ty(),base,offset);
}
static Value *selected(IRBuilder<> &b,Value *base,const Source &s) {
    if(s.peers.empty()) return at(b,base,s.offset);
    return b.CreateLoad(b.getPtrTy(),at(b,base,s.route),"source.store");
}
static void groupOperations(Function *map, const vector<Source> &sources, uint64_t headerBytes, uint64_t frameBytes, unsigned callback) {
    auto *hs=getCall(map,"header_words");
    auto *fs=getCall(map,"frame_words");
    substitute(hs,ConstantInt::get(hs->getType(),headerBytes/8));
    substitute(fs,ConstantInt::get(fs->getType(),frameBytes/8));
    for (auto name:{"begin_group","flush_group","finish_group"}) {
        auto *c=getCall(map,name);
        auto *before=c->getParent();
        auto *resume=before->splitBasicBlock(c,"after.group");
        before->getTerminator()->eraseFromParent();
        IRBuilder<> b(before);
        auto *base=b.CreateLoad(b.getPtrTy(),c->getArgOperand(0));
        auto *null=ConstantPointerNull::get(b.getPtrTy());
        auto *none=b.getInt64(UINT64_MAX);
        Value *cancelled=none;
        for (auto &s:sources) {
            auto *store=at(b,base,s.offset);
            auto *slot=at(b,base,s.slot);
            if (StringRef(name)=="begin_group") {
                invoke(b,s.fresh,{store});
                if(!s.peers.empty()){
                    // Hidden anchors are distinct, nonempty live affine layer
                    // places. Never compare a viewer, account, downstream DB
                    // or a pointer to an application's ordinary data.
                    auto *env=b.CreateLoad(b.getPtrTy(),at(b,map->getArg(callback),8));
                    auto read=[&](unsigned i){return b.CreateLoad(b.getPtrTy(),at(b,env,8*i),"binding");};
                    auto *origin=read(s.anchor);
                    Value *route=store;
                    for(auto i:s.peers) {
                        auto &other=sources.at(i);
                        auto *matches=b.CreateICmpEQ(origin,read(other.anchor),"same.installation");
                        route=b.CreateSelect(matches,selected(b,base,other),route);
                    }
                    b.CreateStore(route,at(b,base,s.route));
                }
                b.CreateStore(s.fetch,slot);
                Value *captures=null;
                if (!s.caps.empty()) {
                    captures=at(b,slot,16);
                    auto *env=b.CreateLoad(b.getPtrTy(),at(b,map->getArg(callback),8));
                    for (unsigned j=0;j<s.caps.size();j++) {
                        auto *cap=b.CreateLoad(b.getPtrTy(),at(b,env,8*s.caps[j]));
                        b.CreateStore(cap,at(b,captures,8*j));
                    }
                }
                b.CreateStore(captures,at(b,slot,8));
            } else if (StringRef(name)=="finish_group") {
                invoke(b,s.discard,{store});
            } else {
                auto *result=invoke(b,s.dispatch,{store,slot,b.getTrue()});
                // The second reviewed driver records the first waiter of
                // each pending source. Preserve the first observed stop.
                require(result->getType()==c->getType(),"inconsistent dispatch result",c);
                if (result->getType()->isIntegerTy(64))
                    cancelled=b.CreateSelect(b.CreateICmpEQ(cancelled,none),result,cancelled);
            }
        }
        b.CreateBr(resume);
        substitute(c,c->getType()->isIntegerTy(64)?cancelled:b.getInt8(0));
    }
}

// Keep only values used across a resume edge in the new persistent store.
static void optimize(Function &f) {
    LoopAnalysisManager lam;
    FunctionAnalysisManager fam;
    CGSCCAnalysisManager cgam;
    ModuleAnalysisManager mam;
    PassBuilder pb;
    pb.registerModuleAnalyses(mam); pb.registerCGSCCAnalyses(cgam);
    pb.registerFunctionAnalyses(fam); pb.registerLoopAnalyses(lam);
    pb.crossRegisterProxies(lam,fam,cgam,mam);
    FunctionPassManager passes;
    passes.addPass(SROAPass(SROAOptions::PreserveCFG));
    passes.addPass(DCEPass());
    passes.run(f,fam);
}
struct Cut {
    std::set<BasicBlock*> before,after;
    Cut(BasicBlock *resume,BasicBlock *entry) {
        vector<BasicBlock*> frontier;
        for (auto *pred:predecessors(resume)) if (pred!=entry) frontier.push_back(pred);
        while (!frontier.empty()) {
            auto *bb=frontier.back(); frontier.pop_back();
            if (bb==entry || !before.insert(bb).second) continue;
            for (auto *pred:predecessors(bb)) frontier.push_back(pred);
        }
        frontier.push_back(resume);
        while (!frontier.empty()) {
            auto *bb=frontier.back(); frontier.pop_back();
            if (!after.insert(bb).second) continue;
            for (auto *next:successors(bb)) frontier.push_back(next);
        }
    }
};
static bool crosses(AllocaInst *slot, const vector<Cut> &cuts) {
    std::set<BasicBlock*> accesses;
    vector<Value*> pending{slot};
    std::set<Value*> seen;
    while (!pending.empty()) {
        auto *p=pending.back(); pending.pop_back();
        if (!seen.insert(p).second) continue;
        for (auto *u:p->users()) {
            auto *inst=cast<Instruction>(u);
            if (isa<GetElementPtrInst>(inst) || isa<BitCastInst>(inst)) pending.push_back(inst);
            else {
                if (auto *s=dyn_cast<StoreInst>(inst); s && s->getValueOperand()==p) return true;
                if (!isa<StoreInst>(inst) && !isa<LoadInst>(inst) && !isa<CallInst>(inst)) return true;
                accesses.insert(inst->getParent());
            }
        }
    }
    for (auto &cut:cuts) {
        bool first=false,last=false;
        for (auto *bb:accesses) { first|=cut.before.count(bb); last|=cut.after.count(bb); }
        if (first&&last) return true;
    }
    return false;
}
static uint64_t spill(Function *step, BasicBlock *entry, Value *frame, const vector<BasicBlock*> &resume) {
    // Constant projections into owned storage can be recomputed at every invocation.
    for (auto &bb:*step) if (&bb!=entry) for (auto &i:make_early_inc_range(bb)) {
        if (auto *gep=dyn_cast<GetElementPtrInst>(&i); gep && gep->hasAllConstantIndices()) {
            auto *p=dyn_cast<Instruction>(gep->getPointerOperand());
            if (!p || p->getParent()==entry) gep->moveBefore(entry->getTerminator()->getIterator());
        }
    }
    // After adding resume edges, a use not dominated by its old definition has
    // to read the value produced during the earlier invocation.
    DominatorTree dt(*step);
    vector<Instruction*> live;
    for (auto &i:instructions(step)) {
        if (i.getParent()==entry || isa<AllocaInst>(i) || i.getType()->isVoidTy()) continue;
        for (auto &u:i.uses()) if (!dt.dominates(&i,u)) { live.push_back(&i); break; }
    }
    for (auto *i:live) {
        require(!i->isTerminator(),"value terminator across suspension",i);
        DemoteRegToStack(*i,false,entry->getTerminator()->getIterator());
    }
    const auto &dl=step->getDataLayout();
    vector<Cut> cuts;
    for (auto *bb:resume) cuts.emplace_back(bb,entry);
    vector<AllocaInst*> slots;
    for (auto &i:instructions(step)) if (auto *a=dyn_cast<AllocaInst>(&i); a && crosses(a,cuts)) slots.push_back(a);
    uint64_t size=8;
    IRBuilder<> b(cast<Instruction>(frame)->getNextNode());
    for (auto *slot:slots) {
        auto bytes=slot->getAllocationSize(dl);
        require(bytes && !bytes->isScalable() && slot->getAlign()<=Align(8),"unsupported state storage",slot);
        size=alignTo(size,slot->getAlign());
        auto *p=at(b,frame,size);
        slot->replaceAllUsesWith(p);
        slot->eraseFromParent();
        size+=std::max<uint64_t>(1,bytes->getFixedValue());
    }
    return alignTo(size,8);
}
static void lower(CallInst *site) {
    bool waves=is(site->getCalledFunction(),"waves");
    unsigned callback=2;
    auto cb=closureAt(site,site->getArgOperand(callback));
    auto label=sym(site->getFunction()).member;
    auto group=fnid(site->getFunction())+":"+fnid(site->getCalledFunction())+":"+adapterID(cb.code);
    require(groups.contains(group),"group missing from the inspection report",site);
    errs()<<"group "<<label<<":";
    if (!suspending.count(cb.code)) {
        errs()<<" no direct reads\n";
        return;
    }
    auto *map=specialize(site->getCalledFunction(),"group."+label);
    auto *tick=getCall(map,waves?"wave_step":"step");
    auto *step=specialize(tick->getCalledFunction(),"resume."+label);
    require(step->arg_size()==(waves?8:6) && step->getReturnType()->isIntegerTy(8) && step->getArg(3)->getType()->isPointerTy() && step->getArg(4)->getType()->isIntegerTy(64),"unsupported callback ABI");
    site->setCalledFunction(map);
    tick->setCalledFunction(step);
    expand(step,cb.code);
    if (std::getenv("GB_DUMP_GROUP_IR")) step->print(errs());
    auto &ctx=step->getContext();
    vector<std::pair<CallInst*,unsigned>> sites;
    std::map<string,unsigned> keys;
    vector<Source> sources;
    uint64_t header=0;
    for (auto *c:calls(step)) if (is(c->getCalledFunction(),"load")) {
        require(c->arg_size()==(c->hasStructRetAttr()?4:3),"unsupported load ABI",c);
        auto fetch=closureAt(c,c->getArgOperand(c->arg_size()-1));
        require(!suspending.count(fetch.code),"reentrant fetch",fetch.code);
        vector<unsigned> caps;
        captureBindings(c,fetch,caps);
        DominatorTree dt(*step);
        auto anchor=provenance(c->getArgOperand(c->arg_size()-2),step,c,dt);
        auto identity=readIdentity(c,fetch,group);
        auto id=identity+":"+std::to_string(anchor);
        auto [it,added]=keys.emplace(id,sources.size());
        if (added) {
            sources.emplace_back(c->getCalledFunction(),fetch.code,identity,caps,header,anchor);
            for(unsigned j=0;j+1<sources.size();++j) {
                if(sources[j].identity==identity)
                    sources.back().peers.push_back(j);
            }
            header=sources.back().end;
        }
        sites.emplace_back(c,it->second);
    }
    require(!sites.empty(),"lost all reads",site);
    auto *start=&step->getEntryBlock();
    auto *entry=BasicBlock::Create(ctx,"load.state",step,start);
    IRBuilder<> b(entry);
    auto *base=b.CreateLoad(b.getPtrTy(),step->getArg(3),"group");
    auto *stride=cast<BinaryOperator>(b.CreateMul(step->getArg(4),b.getInt64(4096),"offset"));
    auto *storage=waves?b.CreateLoad(b.getPtrTy(),step->getArg(5),"states"):base;
    auto *frame=b.CreatePtrAdd(storage,b.CreateAdd(stride,b.getInt64(waves?0:header)),"frame");
    b.CreateBr(start);
    vector<BasicBlock*> resume;
    for (auto [c,which]:sites) {
        auto &s=sources.at(which);
        auto *before=c->getParent();
        auto *answer=before->splitBasicBlock(c,"answer");
        auto *pause=BasicBlock::Create(ctx,"pause",step,answer);
        before->getTerminator()->eraseFromParent();
        b.SetInsertPoint(before);
        unsigned keyIndex=c->hasStructRetAttr()?1:0;
        auto *key=c->getArgOperand(keyIndex);
        vector<Value*> inputs={selected(b,base,s),key,step->getArg(step->arg_size()-1)};
        if (s.queue->arg_size()==4) inputs.push_back(step->getArg(4));
        auto *slot=invoke(b,s.queue,inputs);
        auto *blocked=BasicBlock::Create(ctx,"stopped",step,answer);
        auto *queued=BasicBlock::Create(ctx,"queued",step,answer);
        b.CreateCondBr(b.CreateICmpEQ(slot,b.getInt64(UINT64_MAX)),blocked,queued);
        b.SetInsertPoint(blocked);
        b.CreateRet(b.getInt8(2));
        b.SetInsertPoint(queued);
        auto *hit=invoke(b,s.ready,{selected(b,base,s),slot});
        b.CreateCondBr(hit,answer,pause);
        b.SetInsertPoint(pause);
        resume.push_back(answer);
        b.CreateStore(b.getInt64(resume.size()),frame);
        b.CreateRet(b.getInt8(0));
        b.SetInsertPoint(c);
        vector<Value*> args;
        if (keyIndex) args.push_back(c->getArgOperand(0));
        args.insert(args.end(),{selected(b,base,s),slot});
        substitute(c,invoke(b,s.answer,args));
    }
    // Promote before adding control edges; new cross-resume values are spilled below.
    vector<AllocaInst*> initial;
    for (auto &i:instructions(step)) if (auto *a=dyn_cast<AllocaInst>(&i)) initial.push_back(a);
    for (auto *a:initial) a->moveBefore(*entry,entry->begin());
    require(!verifyFunction(*step,&errs()),"invalid graph before splitting");
    optimize(*step);
    entry->getTerminator()->eraseFromParent();
    b.SetInsertPoint(entry);
    auto *bad=BasicBlock::Create(ctx,"bad.pc",step);
    IRBuilder<>(bad).CreateUnreachable();
    auto *pc=b.CreateLoad(b.getInt64Ty(),frame);
    auto *go=b.CreateSwitch(pc,bad,resume.size()+1);
    go->addCase(b.getInt64(0),start);
    for (unsigned i=0;i<resume.size();i++) go->addCase(b.getInt64(i+1),resume[i]);
    auto bytes=spill(step,entry,frame,resume);
    stride->setOperand(1,b.getInt64(bytes));
    if (waves) {
        auto *required=getCall(site->getFunction(),"required_frame");
        substitute(required,ConstantInt::get(required->getType(),bytes));
    }
    require(!verifyFunction(*step,&errs()),"invalid generated resume graph");
    groupOperations(map,sources,header,bytes,callback);
    errs()<<"  sources="<<sources.size()<<" suspensions="<<sites.size()<<" group="<<header<<" B state="<<bytes<<" B\n";
}
// Multiple native test roots can include the same group. Their descriptions
// must agree. Live installation equality is checked by groupOperations.
static void readPlan(StringRef path) {
    std::ifstream in(path.str());string line;
    string group;
    size_t checked=0,plans=0;
    bool complete=false;
    while (std::getline(in,line)) {
        std::istringstream row(line);
        string kind,owner,primitive,cb;
        if (!(row>>kind)) continue;
        require(kind!="refused" && kind!="!","group failed the BIR screen");
        if (kind=="screened") {
            checked++;
            group.clear();
            complete=false;
        } else if (kind=="group-proof") {
            require(checked==plans+1 && bool(row>>owner>>primitive>>cb),"invalid group proof");
            group=owner+":"+primitive+":"+cb;
            groups.insert(group);
            plans++;
        } else if (kind=="read-proof") {
            Location at;
            string expr,mode,reader,target;
            require(!group.empty() && bool(row>>owner>>at.first>>at.second>>expr>>primitive>>mode>>reader>>target)
                    && expr.find_first_not_of("0123456789")==string::npos && (mode=="direct" || mode=="parameter"),
                    "invalid read proof");
            auto &site=reads[owner][at];
            if (site.expression.empty()) site={expr,primitive,mode,{}};
            require(site.expression==expr && site.load==primitive && site.kind==mode,"conflicting read proofs");
            auto [it,added]=site.targets.emplace(std::make_pair(group,reader),target);
            require(added || it->second==target,"conflicting fetch targets");
        } else if (StringRef(kind).starts_with("groups=")) {
            string result;
            require(bool(row>>result) && result=="refused=0" && checked==plans,"group proof incomplete");
            group.clear();
            complete=true;
        }
    }
    require(complete && plans>0,"missing or incomplete inspection report");
}
int main(int argc,char **argv) {
    if (argc!=5) refuse("an inspection report is required");
    readPlan(argv[4]);
    std::ifstream stream(argv[1]); string line;
    while (std::getline(stream,line)) {
        std::istringstream in(line);
        string kind,hex; Symbol row;
        if (in>>kind>>hex>>row.pkg>>row.ns>>row.member>>row.id && kind=="symbol") symbols.emplace(hex,row);
    }
    LLVMContext ctx;
    SMDiagnostic err;
    auto m=parseIRFile(argv[2],err,ctx);
    if (!m) { err.print("lower",errs()); return 1; }
    require(m->getDataLayout().getPointerSize()==8,"this lab only supports a 64-bit target");
    mark(*m);
    vector<CallInst*> maps;
    for (auto &f:*m) for (auto *c:calls(&f)) if (is(c->getCalledFunction(),"map") || is(c->getCalledFunction(),"waves")) maps.push_back(c);
    require(!maps.empty(),"no verified map call");
    for (auto *c:maps) if(is(c->getCalledFunction(),"waves")) {
        auto cb=closureAt(c,c->getArgOperand(2));
        std::map<uint64_t,CallInst*> markers;
        for(auto *m:calls(c->getFunction())) if(is(m->getCalledFunction(),"groups_reads")) {
            require(m->getType()->isIntegerTy(64) && m->hasOneUse(),"incorrect selection marker",m);
            auto *use=dyn_cast<CallInst>(*m->user_begin());
            require(use && sym(use->getCalledFunction()).member=="set_word" && use->arg_size()==3 && use->getArgOperand(2)==m,
                    "cannot bind selection word",m);
            auto *index=dyn_cast<ConstantInt>(use->getArgOperand(1));
            require(index && index->getZExtValue()==markers.size(),"selection words out of order",use);
            markers.emplace(index->getZExtValue(),m);
        }
        require(!markers.empty(),"no selection words",c);
        auto mask=readsMask(cb.code,markers.size());
        errs()<<"path "<<sym(c->getFunction()).member<<" mask=";
        for(auto [i,marker]:markers) {
            errs()<<(i?",":"")<<mask[i];
            substitute(marker,ConstantInt::get(marker->getType(),mask[i]));
        }
        errs()<<"\n";
    }
    if(const char *before=std::getenv("GB_CONTROL")){
        std::error_code ec;
        raw_fd_ostream control(before,ec);
        require(!ec,ec.message());
        m->print(control,nullptr);
    }
    markReadSites(*m);
    for (auto *c:maps) lower(c);
    require(!verifyModule(*m,&errs()),"invalid generated module");
    std::error_code ec;
    raw_fd_ostream out(argv[3],ec);
    require(!ec,ec.message());
    m->print(out,nullptr);
}
