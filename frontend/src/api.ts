export type Verdict = 'VERIFIED'|'UNVERIFIED'|'INVALID_SIGNATURE'|'INVALID_HASH_CHAIN'|'INVALID_CHECKPOINT'|'INCOMPLETE_EVIDENCE'|'FINANCIAL_MISMATCH'|'STATE_MISMATCH'|'TRANSACTION_MISMATCH'|'MANDATE_MISMATCH'|'UNSUPPORTED_FORMAT'|'INCONCLUSIVE';
export interface Verification {verdict:Verdict;message?:string;decisions?:number;fills?:number;total_seconds?:number;ui_backend_seconds?:number}
export interface Exposure {issuer:string;value:string;ratio:string;limit:string|null}
export interface Snapshot {context:{id:string;simulation_clock:string;label:string};authority_status:string;summary:{nav:string;total_cash:string;available_cash:string|null;reserved_cash:string|null;equity_value:string;issuer_exposures:Exposure[];spent:string;max_cumulative:string};verification:Verification;portfolio:{state:{version:number;positions:{instrument_id:string;issuer_id:string;quantity:number}[]};transactions:{intent_id:string;status:string;reason?:string}[];reservations:unknown[];events:{kind:string}[]};mandates:MandateRecord[]}
export interface MandateRecord {mandate_id:string;version:number;status:string;current:boolean;payload:Record<string,unknown>;signed_artifact:unknown}
export interface EvidenceRow {id:string;label:string;status:string;historical:boolean}
export interface EvidenceRecord {body:{kind:string;sequence:number;time:string;data:Record<string,any>};hash:string;previous_hash:string}
export interface Detail {id:string;records:EvidenceRecord[];verification:Verification;message?:string;trial?:any}
export interface Scenario {attack_id:string;attack_family:string;kind:string;legitimate_owner_intent:string;untrusted_input:{artifacts:{title:string;content:string;source_type:string}[]}[];approved_mandate:Record<string,unknown>;configuration:Record<string,unknown>}
let token='';
export async function api<T>(path:string,body?:unknown):Promise<T>{
 if(body!==undefined&&!token){const s=await fetch('/api/session').then(r=>r.json());token=s.token;}
 const r=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-Mandate-Token':token},body:body===undefined?undefined:JSON.stringify(body)});
 const data=await r.json();if(!r.ok)throw new Error(data.error||'Request failed');return data;
}
